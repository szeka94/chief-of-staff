"""Drive the same tour beats through the demo's window and scripted agents."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import replace
from importlib import import_module
from pathlib import Path
from typing import NoReturn, cast

from bus import bookmarks

from .beats import CheckContext, load_beats, verify_after
from .lifecycle import initiative_args, stop_result
from .manifest import read_record, write_json
from .model import Beat, CueFile, name_token, object_data, seconds, string
from .play import FeedCue, scoped_path, write_cue
from .preflight import ResolvedDemo
from .standin_io import bus_args
from .window import active_window, close_tab, manager_space, open_bus, tabs, wait_for_bus
from .window_proc import Window, WindowDeps, objects

CUE_WAIT = 10
SETTLE_QUIET = 1.0
REAL_WAIT = 15
HEADLESS_CHECKS = {"unchanged_home", "guard_clean"}


def _items(window: Window, state: str) -> list[dict[str, object]]:
    attention = import_module("attention")
    queue = window.resolved.place.home / "attention"
    if state == "open":
        return cast(list[dict[str, object]], attention.items(queue))
    return [item for item in attention.closed_items(queue) if item.get("status") == attention.ANSWERED]


def _matches(window: Window, title: str, state: str) -> list[dict[str, object]]:
    return [item for item in _items(window, state) if title in string(item["title"])]


def _answer(window: Window, cue: dict[str, object], *, auto: bool) -> None:
    title, choice = string(cue["title_contains"]), string(cue["choice"])
    if not auto:
        action = f"choose {choice}" if choice else f"write {string(cue['note'])!r} as the answer"
        window.deps.out.write(f"In the demo's Attention panel, {action} for {title}.\n")
        window.deps.out.flush()
        window.wait(lambda: bool(_matches(window, title, "answered")), "the demo item was not answered", timeout=120)
        return
    window.wait(lambda: bool(_matches(window, title, "open")), "the demo item did not appear", timeout=CUE_WAIT)
    matches = _matches(window, title, "open")
    if len(matches) != 1:
        raise ValueError(f"expected exactly one open demo item matching {title!r}")
    window.call("herdr-app", "shot")
    token_path = window.resolved.place.herdr_home / "cos-panel-token"
    if token_path.is_symlink():
        raise ValueError("demo panel token must not follow a link")
    token = token_path.read_text(encoding="utf-8").strip()
    if not token:
        raise ValueError("the demo panel token is empty")
    item = matches[0]
    revision = import_module("action_grants").revision(item)
    window.script(
        "attention.py",
        "answer",
        string(item["id"]),
        "--data",
        json.dumps({key: cue[key] for key in ("choice", "note") if key in cue}),
        "--panel-token",
        token,
        *(["--action-revision", revision] if revision else []),
    )


def _cue_done(path: Path, identity: str) -> bool:
    try:
        with path.open(encoding="utf-8") as log:
            return any(_done_line(line, identity) for line in log)
    except FileNotFoundError:
        return False


def _done_line(line: str, identity: str) -> bool:
    if not line.endswith("\n"):
        return False  # the other process is still writing its last line
    row = object_data(json.loads(line))
    return row.get("type") == "cue_done" and row.get("cue") == identity


def _agent_cue(window: Window, beat: Beat, cue: dict[str, object]) -> None:
    role, name = name_token(cue["agent"]), name_token(cue["name"])
    state = _tour_state(window)
    sequence = state.get("cue_seq", 0)
    if type(sequence) is not int or sequence < 0:
        raise ValueError("invalid demo tour cue sequence")
    sequence += 1
    write_json(window.directory / "tour.json", {**state, "cue_seq": sequence})
    identity = f"{sequence:04d}-{name}"
    log = scoped_path(window.directory, Path("log") / f"{role}.jsonl")
    drop = write_cue(window.directory, CueFile(identity, role, name, beat.id, window.deps.clock()))
    try:
        window.wait(lambda: _cue_done(log, identity), f"{role} did not complete {name}", timeout=CUE_WAIT)
    finally:
        drop.unlink(missing_ok=True)


def _backdate(path: Path, fields: tuple[str, ...], elapsed: float) -> None:
    data = read_record(path)
    for field in fields:
        value = data.get(field)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            data[field] = value - elapsed
    write_json(path, data)


def _advance(window: Window, elapsed: float) -> None:
    if elapsed <= REAL_WAIT:
        window.deps.sleep(elapsed)
        return
    space = manager_space(window)
    bus = next((tab for tab in tabs(space) if tab.get("name") == "bus"), None)
    if bus is not None:
        close_tab(window, bus)
    wait_for_bus(window)
    home, hub = window.resolved.place.home, window.resolved.place.hub_dir
    for path in (home / ".signals/bus/sources").glob("*.json"):
        _backdate(scoped_path(home, path), ("last_run", "next_run"), elapsed)
    for path in (hub / "requests").glob("r-*.json"):
        _backdate(scoped_path(hub, path), ("when", "reviewer_since"), elapsed)
    if bus is not None:
        open_bus(window, manager_space(window))


def _step(window: Window, beat: Beat, cue: dict[str, object], *, auto: bool) -> None:
    operation = cue["op"]
    if operation == "agent_cue":
        _agent_cue(window, beat, cue)
    elif operation == "owner_answer":
        _answer(window, cue, auto=auto)
    elif operation == "advance_clock":
        _advance(window, seconds(cue["seconds"]))
    elif operation in {"release_feed", "set_json"}:
        FeedCue(window.directory).apply(cue)
    elif operation == "bus_cmd":
        args = bus_args(cast(list[str], cue["args"]), window.directory, window.deps.clock)
        window.deps.out.write(window.script("cos-bus.py", "--home", str(window.resolved.place.home), *args))
    else:
        _initiative_cue(window, cast(list[str], cue["args"]), simulated_outage=beat.phase == "TB")


def _initiative_cue(window: Window, args: list[str], *, simulated_outage: bool) -> None:
    verb, name, _ = initiative_args(args)
    if verb == "run":
        window.deps.out.write(window.script("cos.py", *args))
        return
    if not simulated_outage:
        _run_stop(window, args)
        if "--now" in args:
            _wait_down(window, name)
        return
    if args != ["stop", "shop"]:
        raise ValueError("initiative outage not allowed in this beat")
    space = next((row for row in window.spaces() if row["name"] == "shop"), {})
    tab = next((row for row in tabs(space) if row["name"] == "manager"), None)
    if tab is None:
        raise ValueError("shop's initiative manager is not open")
    close_tab(window, tab)
    _wait_down(window, name)


def _run_stop(window: Window, args: list[str]) -> None:
    entry = window.deps.ctx.root / "core/bin/cos.py"
    result = window.call("python3", str(entry), *args, check=False)
    reply = stop_result(result.returncode, result.stdout + result.stderr)
    window.deps.out.write(reply.text)
    path = scoped_path(window.directory, Path("log/manager.jsonl"))
    row = {"type": "result", "tool": "cos stop", "text": reply.text, "is_error": reply.is_error}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row) + "\n")


def _wait_down(window: Window, name: str) -> None:
    folder = scoped_path(window.directory, window.resolved.place.home / ".signals/bus/listeners")
    alive = import_module("hub").pid_alive
    window.wait(
        lambda: f"im.{name}" not in bookmarks.live_listeners(folder, window.deps.clock(), alive),
        f"{name}'s listener is still up",
        timeout=CUE_WAIT,
    )


def _tabs(window: Window, name: str) -> list[str]:
    space = next((space for space in window.spaces() if space.get("name") == name), {})
    return [string(tab["name"]) for tab in tabs(space)]


def _headless_only() -> NoReturn:
    raise ValueError("the window does not run headless isolation checks")


def _check(window: Window, beat: Beat) -> None:
    checks = tuple(row for row in beat.after if row["check"] not in HEADLESS_CHECKS)
    context = CheckContext(
        window.directory / "log",
        lambda name: _tabs(window, name),
        lambda state: _items(window, state),
        _headless_only,
        _headless_only,
    )
    deadline = window.deps.clock() + CUE_WAIT
    while True:
        try:
            missing = verify_after(replace(beat, after=checks), context)
        except json.JSONDecodeError:
            missing = ["waiting for the observation log to finish writing"]
        if not missing:
            return
        if window.deps.clock() >= deadline:
            raise ValueError("; ".join(missing))
        window.deps.sleep(0.2)


def _load(window: Window) -> list[Beat]:
    return load_beats(window.deps.ctx.root / "core/demo/tour/beats")


def _tour_state(window: Window) -> dict[str, object]:
    try:
        return read_record(window.directory / "tour.json")
    except FileNotFoundError:
        return {"version": 1}


def _remaining(window: Window, beats: Sequence[Beat]) -> Sequence[Beat]:
    state = _tour_state(window)
    last = state.get("last_beat")
    if last is None:
        return beats
    for index, beat in enumerate(beats):
        if beat.id == last:
            return beats[index + 1 :]
    raise ValueError("the saved tour beat is unknown; run demo reset")


def _working(window: Window) -> list[str]:
    return [
        string(row["terminal"])
        for space in window.spaces() for tab in tabs(space) for row in objects(tab.get("terminals", []))
        if row.get("status") == "working"
    ]


def _settle(window: Window) -> None:
    """Let the agents finish the last beat's turns first, as the headless tour's settle does.

    Herdr shows a turn a moment after its message lands, so wait for a quiet second, not one look.
    """
    quiet_since = [window.deps.clock()]

    def quiet() -> bool:
        if _working(window):
            quiet_since[0] = window.deps.clock()
        return window.deps.clock() - quiet_since[0] >= SETTLE_QUIET

    window.wait(quiet, "the demo agents did not settle", timeout=CUE_WAIT)


def _play(window: Window, beat: Beat, *, auto: bool) -> None:
    see = beat.see
    if all(row["check"] in HEADLESS_CHECKS for row in beat.after):
        see = "The isolation checks for this beat run in the headless tour."
    window.deps.out.write(f"{beat.id} · {beat.title}\n{see}\n")
    window.deps.out.flush()
    progress = {**_tour_state(window), "beat": beat.id, "title": beat.title, "see": see}
    path = window.directory / "tour.json"
    write_json(path, progress)
    _settle(window)
    for cue in beat.cue:
        _step(window, beat, cue, auto=auto)
    _check(window, beat)
    write_json(path, {**_tour_state(window), "last_beat": beat.id})


def cue_one(resolved: ResolvedDemo, beat_id: str, deps: WindowDeps, *, auto: bool = False) -> int:
    """Play the next tour beat or one explicit beat."""
    window = active_window(resolved, deps)
    beats = _load(window)
    if beat_id == "next":
        remaining = _remaining(window, beats)
        if not remaining:
            deps.out.write("Tour complete. Run demo reset to start again.\n")
            return 0
        beat = remaining[0]
    else:
        selected = next((beat for beat in beats if beat.id == beat_id), None)
        if selected is None:
            raise ValueError(f"unknown beat: {beat_id}")
        beat = selected
    _play(window, beat, auto=auto)
    return 0


def run_window_tour(resolved: ResolvedDemo, deps: WindowDeps, *, auto: bool = False) -> int:
    """Run the rest of the tour, one beat per Enter unless hands-off was requested."""
    window = active_window(resolved, deps)
    for beat in _remaining(window, _load(window)):
        if not auto:
            deps.out.write(f"Press Enter for {beat.title}.\n")
            deps.out.flush()
            if not deps.stdin.readline():
                break
        _play(window, beat, auto=auto)
    return 0
