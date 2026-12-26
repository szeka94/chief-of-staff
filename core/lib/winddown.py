"""Hand off an initiative stop, then clean up only the spaces it owns."""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import io
import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, NamedTuple, Protocol, TextIO

import attention
import flat_toml
import hub
import instance
import still_open
from chat import dock as chat_dock
from herdr import AT_REST, Herdr, HerdrError, Snapshot
from initiative import MANAGER, Initiative

DEFAULT_TIMEOUT = 600
QUIET_POLLS = 2
CHECKLIST = (
    "Wind down this initiative. Close your workers and stop your loops. Journal progress, "
    "put the pick-up point under ## Now in state.md, and commit the records. "
    "Call ready_to_stop(note) last, then end your turn."
)


class Options(NamedTuple):
    """Overrides for one stop; without them the manager's settings decide."""

    now: bool = False
    timeout: int | None = None
    close_space: bool = False


DEFAULT_OPTIONS = Options()


class Settings(NamedTuple):
    """Whether the handoff is enabled and how long it can take."""

    enabled: bool
    timeout: int


def positive_timeout(value: object) -> int:
    """Accept only a positive integer number of seconds."""
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError("stop timeout must be a positive integer number of seconds")
    return value


def settings(path: Path) -> Settings:
    """Read the portfolio settings, keeping immediate stop as the default."""
    try:
        raw = flat_toml.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Settings(enabled=False, timeout=DEFAULT_TIMEOUT)
    section = raw.get("cos", {})
    if not isinstance(section, dict):
        raise TypeError("[cos] must be a section")
    mode = section.get("stop", "now")
    if mode not in ("now", "wind-down"):
        raise ValueError('[cos] stop must be "now" or "wind-down"')
    return Settings(mode == "wind-down", positive_timeout(section.get("stop_timeout", DEFAULT_TIMEOUT)))


def _envelope(to: str, kind: str, title: str, body: str, *, now: float) -> dict[str, str]:
    return {
        "from": "hub",
        "from_desc": "cos stop",
        "to": to,
        "kind": kind,
        "title": title,
        "body": body,
        "file": "",
        "sent": dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(),
    }


@contextmanager
def _request(folder: Path, terminal: str, deadline: float) -> Iterator[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "lock").open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("a wind-down is already in progress") from None
        active = folder / "active"
        with TemporaryDirectory(dir=folder) as tmp:
            request = Path(tmp)
            (request / "target").write_text(json.dumps([terminal, deadline]), encoding="utf-8")
            active.unlink(missing_ok=True)
            active.symlink_to(request.name)
            try:
                yield request
            finally:
                active.unlink()


class Ready(NamedTuple):
    """The acknowledgement supplied by the initiative manager."""

    initiative: str
    note: str
    time: float
    terminal: str


def acknowledge(folder: Path, ready: Ready, clock: Callable[[], float]) -> None:
    """Publish readiness only for the current, unexpired request to this terminal."""
    try:
        request = folder / (folder / "active").readlink()
        terminal, deadline = json.loads((request / "target").read_text(encoding="utf-8"))
        if terminal != ready.terminal or clock() >= deadline:
            raise ValueError("no active wind-down request for this terminal")
        tmp = request / ".ready"
        with tmp.open("x", encoding="utf-8") as stream:
            json.dump(ready._asdict(), stream)
        os.link(tmp, request / "ready")
    except FileNotFoundError:
        raise ValueError("no active wind-down request for this terminal") from None
    except FileExistsError:
        raise ValueError("this wind-down was already acknowledged") from None


class Command(Protocol):
    """The existing cos stop operations used after the handoff."""

    home: Path
    herdr: Herdr
    out: TextIO
    poll: float
    sleep: Callable[[float], None]
    clock: Callable[[], float]

    def load(self, name: str) -> Initiative | None:
        """Load the initiative or report its configuration problems."""
        ...

    def say(self, text: str) -> None:
        """Write a line of the stop report."""
        ...

    def stop_parts(self, ini: Initiative, names: list[str], *, force: bool) -> int:
        """Stop selected parts in the supplied order."""
        ...


def _target(cos: Command, ini: Initiative) -> str:
    snap = cos.herdr.snapshot()
    tab = ini.parts[MANAGER].tab
    candidates = {t["terminal"] for t in snap.live_terminals(snap.tab(ini.space, tab))}
    away = attention.parked(cos.herdr, snap, ini.space, tab)
    if away:
        candidates.add(away["terminal"])
    managers = (
        [
            agent.id
            for agent in hub.discover(cos.herdr, cos.home).agents.values()
            if agent.id in candidates and agent.role == hub.INITIATIVE_MANAGER and agent.initiative == ini.name
        ]
        if candidates
        else []
    )
    if len(managers) > 1:
        raise ValueError("more than one initiative manager is running in the selected part")
    return next(iter(managers), "")


def _quiet(herdr: Herdr, terminal: str) -> bool:
    snap = herdr.snapshot()
    found = attention.locate(snap.spaces, terminal)
    if not found:
        return terminal not in snap.live
    return all(t.get("status") in AT_REST for t in snap.live_terminals(found[1]) if t["terminal"] == terminal)


def _wait(cos: Command, request: Path, terminal: str, deadline: float) -> str | None:
    quiet = 0
    while cos.clock() < deadline:
        ready = request / "ready"
        if ready.is_file():
            quiet = quiet + 1 if _quiet(cos.herdr, terminal) else 0
            if quiet >= QUIET_POLLS and cos.clock() < deadline:
                return str(json.loads(ready.read_text(encoding="utf-8"))["note"])
        cos.sleep(max(0.0, min(cos.poll, deadline - cos.clock())))
    return None


def _handoff(cos: Command, ini: Initiative, spool: hub.Spool, target: Target, *, now: float) -> bool:
    msg = _envelope(target.terminal, "task", "Wind down", CHECKLIST, now=now)
    queued = spool.put(target.terminal, msg, name=f"wind-down-{target.request.name}.json")
    try:
        note = _wait(cos, target.request, target.terminal, target.deadline)
    finally:
        queued.unlink(missing_ok=True)
    if note is not None:
        cos.say(f"{ini.name}: ready to stop: {note}")
        return True
    cos.say(f"{ini.name}: wind-down timed out after {target.wait} s; stopped nothing")
    try:
        screen = cos.herdr.read(target.terminal, lines=10)
        cos.say("\n".join(screen.rstrip().splitlines()[-10:]))
    except HerdrError as exc:
        cos.say(f"could not read the initiative manager's screen: {exc}")
    return False


class Spaces:
    """Apply the hub's folder ownership, without allowing another configured space."""

    def __init__(self, home: Path, ini: Initiative) -> None:
        initiatives = hub.initiatives(home)
        self.ini = ini
        self.foreign = {other.space for name, other in initiatives.items() if name != ini.name}
        self.foreign.update(
            name for name in instance.initiative_managers(home) if name != ini.name and name not in initiatives
        )
        self.foreign.add(hub.MANAGER_SPACE)
        self.folders = hub.Folders({name: [other.folder, *other.repos] for name, other in initiatives.items()})

    def owns(self, snap: Snapshot, space: dict[str, Any], *, configured_only: bool) -> bool:
        """Never claim a space assigned to another initiative, even by a conflicting folder."""
        if space.get("name") in self.foreign:
            return False
        owners = {self.folders.initiative([folder]) for folder in snap.folders(space)} - {""}
        if owners - {self.ini.name}:
            return False
        configured = snap.space(self.ini.space)
        return space is configured or (not configured_only and owners == {self.ini.name})


def _protected(herdr: Herdr, initiative: str, tab: dict[str, Any]) -> bool:
    for term in tab.get("terminals", []):
        address = term.get("terminal")
        labels = herdr.labels_of(address) if address else {}
        origin = labels.get("attention.tab")
        if (
            (origin and origin != tab.get("id"))
            or labels.get(attention.RESUMED)
            or labels.get("cos.role") == hub.MANAGER
            or labels.get("cos.initiative", initiative) != initiative
        ):
            return True
    return False


def _clean_space(cos: Command, space: dict[str, Any], ini: Initiative, keep: set[str], *, force: bool) -> None:
    sid = space["id"]
    for old in space.get("tabs", []):
        snap = cos.herdr.snapshot()
        current = next((item for item in snap.spaces if item.get("id") == sid), {})
        tab = next((item for item in current.get("tabs", []) if item.get("id") == old.get("id")), None)
        if tab is None or not tab.get("id") or tab.get("name") in keep:
            continue
        label = f"{current.get('name')} / {tab.get('name') or tab['id']}"
        if _protected(cos.herdr, ini.name, tab):
            cos.say(f"{label}: left a protected tab")
        elif snap.working(tab) and not force:
            cos.say(f"{label}: left a working tab (--force closes it)")
        elif still_open.stays(cos.herdr, snap, tab):
            cos.say(f"{label}: left open: something of the owner's is in it")
        else:
            cos.herdr.do("tab.close", {"id": tab["id"], "confirmed": True})
            cos.say(f"{label}: closed leftover tab")
    current = next((item for item in cos.herdr.snapshot().spaces if item.get("id") == sid), {})
    if current and current.get("tabs") == []:
        cos.herdr.do("space.close", {"id": sid, "confirmed": True})
        cos.say(f"{current.get('name')}: closed empty space")


def _sweep(cos: Command, spaces: Spaces, keep: set[str], *, configured_only: bool, force: bool) -> None:
    snap = cos.herdr.snapshot()
    for space in snap.spaces:
        if space.get("id") and spaces.owns(snap, space, configured_only=configured_only):
            _clean_space(cos, space, spaces.ini, keep if space is snap.space(spaces.ini.space) else set(), force=force)


def _selected_safe(cos: Command, spaces: Spaces, names: list[str]) -> bool:
    snap = cos.herdr.snapshot()
    ini = spaces.ini
    space = snap.space(ini.space)
    if ini.space in spaces.foreign or (space is not None and not spaces.owns(snap, space, configured_only=True)):
        return False
    return not any(
        _protected(cos.herdr, ini.name, tab)
        for name in names
        if ini.parts[name].in_tab
        if (tab := snap.tab(ini.space, ini.parts[name].tab)) is not None
    )


def _stop(cos: Command, ini: Initiative, names: list[str], run: Run) -> int:
    options = run.options
    conf = settings(cos.home / "manager.toml") if not options.now else Settings(enabled=False, timeout=DEFAULT_TIMEOUT)
    wait = conf.timeout if options.timeout is None else positive_timeout(options.timeout)
    target = _target(cos, ini) if conf.enabled and MANAGER in names and cos.herdr.available() else ""
    if target:
        return _graceful(cos, Selection(ini, names, run.force), run, target, wait=wait)
    if options.close_space and cos.herdr.available():
        return _stop_and_sweep(cos, Selection(ini, names, run.force), Spaces(cos.home, ini), configured_only=True)
    return cos.stop_parts(ini, names, force=run.force)


class Target(NamedTuple):
    """The terminal and deadline of a single request."""

    request: Path
    terminal: str
    deadline: float
    wait: int


class Selection(NamedTuple):
    """The parts selected for a stop and whether it may close working tabs."""

    ini: Initiative
    names: list[str]
    force: bool


def _graceful(cos: Command, sel: Selection, run: Run, terminal: str, *, wait: int) -> int:
    spaces = Spaces(cos.home, sel.ini)
    spool, deadline = run.spool(), cos.clock() + wait
    with _request(spool.root / "winddown" / sel.ini.name, terminal, deadline) as request:
        if not _handoff(cos, sel.ini, spool, Target(request, terminal, deadline, wait), now=run.now()):
            return 1
        if _target(cos, sel.ini) not in ("", terminal):
            raise ValueError("the initiative manager changed; stopped nothing")
        return _stop_and_sweep(cos, sel, spaces, configured_only=False)


def _stop_and_sweep(cos: Command, sel: Selection, spaces: Spaces, *, configured_only: bool) -> int:
    if not _selected_safe(cos, spaces, sel.names):
        raise ValueError("the selected tabs are protected; stopped nothing")
    result = cos.stop_parts(sel.ini, sel.names, force=sel.force)
    keep = {p.tab for name, p in sel.ini.parts.items() if name not in sel.names}   # a stack's own tab too
    if MANAGER in sel.ini.parts and MANAGER not in sel.names:
        keep.add(chat_dock.TAB)                   # the initiative manager's chat stays with it
    _sweep(cos, spaces, keep, configured_only=configured_only, force=sel.force)
    return result


class Run(NamedTuple):
    """Inputs for one stop, with runtime resources resolved only if they're needed."""

    options: Options
    force: bool
    spool: Callable[[], hub.Spool]
    now: Callable[[], float]


def stop(cos: Command, name: str, words: list[str], run: Run) -> int:
    """Stop the selected parts, using the configured wind-down when applicable."""
    ini = cos.load(name)
    if ini is None:
        return 1
    try:
        names = list(reversed(ini.words(words)))
    except ValueError as exc:
        cos.say(f"cos: {exc}")
        return 1
    try:
        return _stop(cos, ini, names, run)
    except (HerdrError, OSError, TypeError, ValueError) as exc:
        cos.say(f"cos: {name}: {exc}")
        return 1


def arguments(parser: argparse.ArgumentParser) -> None:
    """Register stop-only wind-down options."""
    parser.add_argument("--now", action="store_true", help="stop immediately, without a checklist")
    parser.add_argument("--timeout", type=int, help="wind-down deadline in seconds (default: [cos] stop_timeout)")
    parser.add_argument("--close-space", action="store_true", help="also clean up the configured space")
    parser.add_argument("--report-to", help=argparse.SUPPRESS)


def from_cli(cos: Command, args: argparse.Namespace, run: Run) -> int:
    """Run stop and, for a detached hub call, spool its single captured report."""
    if not args.report_to:
        return stop(cos, args.initiative, args.words, run)
    if Path(args.report_to).name != args.report_to or args.report_to in (".", ".."):
        raise ValueError("invalid stop report terminal")
    out, capture = cos.out, io.StringIO()
    cos.out = capture
    try:
        result = stop(cos, args.initiative, args.words, run)
    finally:
        cos.out = out
    text = capture.getvalue().strip() or "No parts to stop."
    cos.say(text)
    run.spool().put(args.report_to, _envelope(args.report_to, "report", f"Stop {args.initiative}", text, now=run.now()))
    return result
