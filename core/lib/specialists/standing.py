"""Expose checked standing sessions as cos parts, with one prepared job per start."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from datetime import datetime
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, Protocol

import attention
import harness
import hub
import initiative
from herdr import Herdr, HerdrError, Snapshot
from hubtools.specialist_launch import Context, _argv, _source, _Target
from place import Place

from . import interface, job, registry, store

_KIND = "specialist"


class Command(Protocol):
    """The shared cos tab operations used by a standing part."""

    home: Path
    me: str

    @property
    def place(self) -> Place:
        """The portfolio's Herdr and hub resources."""
        ...

    @property
    def herdr(self) -> Herdr:
        """The Herdr client for those resources."""
        ...

    def say(self, text: str) -> None:
        """Explain the result to the caller."""
        ...

    def bring_home(self, ini: initiative.Initiative, part: initiative.Part, label: str, busy: str) -> bool:
        """Return a session parked by Discuss before closing its tab."""
        ...

    def wait_quiet(self, ini: initiative.Initiative, part: initiative.Part, label: str) -> None:
        """Wait for an idle tab before restarting."""
        ...

    def start_claude(self, ini: initiative.Initiative, part: initiative.Part, argv: list[str]) -> tuple[bool, str]:
        """Start and verify the harness in the selected tab."""
        ...


class LaunchContext(NamedTuple):
    """Explicit code and user paths, environment, and launch time."""

    root: Path
    user_home: Path
    env: Mapping[str, str]
    now: datetime


class RestartOptions(NamedTuple):
    """The conversation override and busy-tab options from cos restart."""

    session: str
    when_idle: bool
    force: bool


def _add_parts(home: Path, ref: store.HomeRef, room: initiative.Initiative) -> None:
    for _, name in registry.approved_instances(home, ref):
        cls = registry.standing_class(home, name)
        if cls is None and not store.standing_record(home, ref, name).is_file():
            continue
        if name == initiative.MANAGER or name in room.parts:
            room.problem(f"standing specialist {name}: its part name is already reserved")
            continue
        part = initiative.Part(name)
        part.kind = _KIND
        part.folder = (room.folder / cls.folder).resolve() if cls else room.folder
        room.parts[name] = part


def load(home: Path, name: str) -> initiative.Initiative:
    """Read the declared parts and include the home's approved standing classes."""
    if name == "owner" and not (initiative.notes_folder(home, name) / initiative.FILE).is_file():
        room = initiative.Initiative(name, home)
        room.space = hub.MANAGER_SPACE
        _add_parts(home, store.HomeRef.owner(), room)
        if room.parts or room.problems:
            return room
    if not initiative.NAME.fullmatch(name):
        return initiative.load(home, name)
    return initiative.load(home, name, add_parts=partial(_add_parts, home, store.HomeRef.for_initiative(name)))


def names(home: Path) -> list[str]:
    """Include the owner's area in cos status only when it has standing parts."""
    declared = initiative.names(home)
    if "owner" not in declared and load(home, "owner").parts:
        return sorted([*declared, "owner"])
    return declared


def _ref(home: Path, room: initiative.Initiative) -> store.HomeRef:
    return store.HomeRef.owner() if room.notes == home else store.HomeRef.for_initiative(room.name)


def _record(home: Path, room: initiative.Initiative, part: initiative.Part) -> Path:
    return store.standing_record(home, _ref(home, room), part.name)


def _terminal(path: Path) -> str:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))["terminal"]
    except (FileNotFoundError, ValueError, TypeError, KeyError):
        return ""
    return value if isinstance(value, str) else ""


def _owns(tab: dict[str, list[dict[str, str]]], terminal: str) -> bool:
    return any(term["terminal"] == terminal for term in tab.get("terminals", []))


def state(cos: Command, room: initiative.Initiative, part: initiative.Part, snap: Snapshot | None) -> tuple[str, str]:
    """Identify a tracked standing tab, never treating a namesake as the instance."""
    if snap is None:
        return "unknown", "no Herdr to look in"
    terminal = _terminal(_record(cos.home, room, part))
    tab = snap.tab(room.space, part.tab)
    if tab is not None and _owns(tab, terminal) and harness.is_agent(snap.live.get(terminal, {}).get("agent")):
        return "running", f"tab {part.tab}"
    if terminal in snap.live and (tab is None or not _owns(tab, terminal)):
        try:
            away = attention.parked(cos.herdr, snap, room.space, part.tab)
        except HerdrError as exc:
            return "unknown", f"can't tell whether Discuss moved it: {exc}"
        return (
            ("running", "below an Attention item")
            if away and away["terminal"] == terminal
            else ("unknown", "the specialist is not in its own tab")
        )
    if tab is not None and (not terminal or not _owns(tab, terminal)):
        return "unknown", f"tab {part.tab} is not this specialist's running tab"
    return "stopped", "no standing session"


def _job_name(home: Path, ref: store.HomeRef, cls: str, at: datetime) -> str:
    stem = f"{at:%Y-%m-%d}-standing"
    name, suffix = stem, 1
    while store.job_record(home, ref, cls, name).exists():
        suffix += 1
        name = f"{stem}-{suffix}"
    return name


class _Prepared(NamedTuple):
    job: job.Job
    argv: list[str]
    app: str
    manifest: job.Launch


def _prepare(cos: Command, room: initiative.Initiative, part: initiative.Part, ctx: LaunchContext) -> _Prepared:
    home, ref, name = cos.home, _ref(cos.home, room), part.name
    at = ctx.now.isoformat(timespec="seconds")
    cls = registry.standing_class(home, name)
    checked = registry.availability(home, ref, name, run_check=registry.Run(interface.run_process, at, ctx.user_home))
    if not checked.ok:
        task = f" See {checked.task}." if checked.task else ""
        raise ValueError(f"{name} is unavailable for {ref.label}: {checked.reason}.{task}")
    if cls is None or registry.standing_class(home, name) != cls:
        raise ValueError("the class is not standing or changed during launch preparation")
    prepared = job.load(home, ref, cls, _job_name(home, ref, name, ctx.now))
    if ref.is_owner:
        if cos.herdr.snapshot().space(room.space) is None:
            raise ValueError("the manager's space is not open")
        room.launcher = _source(home, ref).launcher
    if not room.launcher:
        raise ValueError("set launcher in initiative.toml")
    part.folder = (room.folder / cls.folder).resolve()
    if not part.folder.is_dir():
        raise ValueError(f"{part.folder} is not a folder")
    part.prompt = prepared.brief
    launch = Context(home, cos.place.hub_dir, ctx.root, ctx.user_home, "", at)
    # Use the job launch's policy, skills and identity envelope for both lifetimes.
    target = _Target(ref, room, cls, prepared, part, None)
    argv, app, manifest = _argv(launch, target, cos.place, ctx.env)
    store.memory_dir(home, ref, name).mkdir(exist_ok=True)
    return _Prepared(prepared, argv, app, manifest)


def _publish(path: Path, terminal: str) -> None:
    with TemporaryDirectory(dir=path.parent) as folder:
        staging = Path(folder) / path.name
        staging.write_text(json.dumps({"terminal": terminal}) + "\n", encoding="utf-8")
        staging.replace(path)


def _open(cos: Command, room: initiative.Initiative, part: initiative.Part, launch: _Prepared, *, at: datetime) -> bool:
    snap = cos.herdr.snapshot()
    tab = snap.tab(room.space, part.tab)
    if tab is not None and not _owns(tab, _terminal(_record(cos.home, room, part))):
        cos.say(f"{room.name} {part.name}: tab {part.tab} is not this specialist's tab; left it")
        return False
    ok, why = cos.start_claude(room, part, launch.argv)
    if not ok:
        cos.say(f"{room.name} {part.name}: {why}")
        return False
    snap = cos.herdr.snapshot()
    live = snap.live_terminals(snap.tab(room.space, part.tab))
    if not live:
        cos.say(f"{room.name} {part.name}: the new specialist tab is gone")
        return False
    terminal = str(live[0]["terminal"])
    job.record_open(
        launch.job,
        opened_by="",
        harness=launch.app,
        at=at.isoformat(timespec="seconds"),
        session=cos.herdr.labels_of(terminal).get("cos.session", ""),
        launch=launch.manifest,
    )
    _publish(_record(cos.home, room, part), terminal)
    return True


def start(cos: Command, room: initiative.Initiative, part: initiative.Part, ctx: LaunchContext) -> bool:
    """Launch with the same policy, skills, checked interface and job as an on-demand instance."""
    try:
        return _open(cos, room, part, _prepare(cos, room, part, ctx), at=ctx.now)
    except TypeError as exc:
        raise ValueError(str(exc)) from exc


def _close(cos: Command, room: initiative.Initiative, part: initiative.Part, *, force: bool) -> bool:
    label = f"{room.name} {part.name}"
    terminal = _terminal(_record(cos.home, room, part))
    snap = cos.herdr.snapshot()
    if terminal in snap.live and not cos.bring_home(room, part, label, "" if force else "--force closes it"):
        return False
    snap = cos.herdr.snapshot()
    tab = snap.tab(room.space, part.tab)
    if tab is not None:
        if not _owns(tab, terminal):
            cos.say(f"{label}: tab {part.tab} does not belong to this specialist; left it")
            return False
        if snap.working(tab) and not force:
            cos.say(f"{label}: its agent is working; left it (--force closes it)")
            return False
        cos.herdr.do("tab.close", {"id": tab["id"], "confirmed": True})
    elif terminal in snap.live:
        cos.say(f"{label}: the specialist is not in its own tab; left it")
        return False
    cos.say(f"{label}: stopped" if tab else f"{label}: not running")
    return True


def stop(cos: Command, room: initiative.Initiative, part: initiative.Part, *, force: bool) -> bool:
    """Stop only the tracked tab; do not ask the watchdog to report an intentional stop."""
    if not cos.herdr.available():
        cos.say(f"{room.name} {part.name}: no Herdr to stop its tab")
        return False
    if not _close(cos, room, part, force=force):
        return False
    _record(cos.home, room, part).unlink(missing_ok=True)
    return True


def restart(
    cos: Command,
    name: str | None,
    words: list[str],
    context: Callable[[], LaunchContext],
    *,
    options: RestartOptions,
) -> int | None:
    """Handle an explicitly named standing part; otherwise leave legacy restart alone."""
    if name is None or len(words) != 1 or words[0] == initiative.MANAGER:
        return None
    if not initiative.NAME.fullmatch(name):
        return None
    ref = store.HomeRef.for_initiative(name)
    if name == "owner" and not (initiative.notes_folder(cos.home, name) / initiative.FILE).is_file():
        ref = store.HomeRef.owner()
    if (ref, words[0]) not in registry.approved_instances(cos.home, ref):
        return None
    room = load(cos.home, name)
    part = room.parts.get(words[0])
    if part is None or part.kind != _KIND:
        return None
    try:
        return _restart(cos, room, part, context(), options=options)
    except (OSError, ValueError, TypeError, HerdrError) as exc:
        cos.say(f"{name} {part.name}: {exc}")
        return 1


def _restart(
    cos: Command,
    room: initiative.Initiative,
    part: initiative.Part,
    ctx: LaunchContext,
    *,
    options: RestartOptions,
) -> int:
    if room.problems:
        raise ValueError("; ".join(room.problems))
    if options.session:
        raise ValueError("standing restart starts a new job; omit --session")
    if not cos.herdr.available():
        raise ValueError("no Herdr to restart its tab")
    terminal = _terminal(_record(cos.home, room, part))
    if terminal and terminal == cos.place.terminal(cos.me, ctx.env):
        raise ValueError("restart a standing specialist from outside its own tab")
    label = f"{room.name} {part.name}"
    if options.when_idle:
        if not cos.bring_home(room, part, label, ""):
            return 1
        cos.wait_quiet(room, part, label)
    prepared = _prepare(cos, room, part, ctx)
    if not _close(cos, room, part, force=options.force or options.when_idle):
        return 1
    return int(not _open(cos, room, part, prepared, at=ctx.now))


def tracked(home: Path) -> dict[tuple[str, str], str]:
    """Return terminals of expected standing parts, excluding intentional stops."""
    return {
        (ref.initiative, name): terminal
        for ref, name in registry.approved_instances(home)
        if (terminal := _terminal(store.standing_record(home, ref, name)))
    }
