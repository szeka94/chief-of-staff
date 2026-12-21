"""Bring a manager's tab back from any state, one start at a time.

An initiative manager can be found running, gone (no tab), or as the shell its agent left behind
when it ended or never got past a prompt. `cos run` and `cos restart` use this module to tell those
apart (agent_terminals), to never open a second one beside a start already under way (Starts), to
refuse when two spaces answer to one name (one_space), to record Claude Code's trust in the home it
adds (trust_home), to find the conversation to resume when nothing running names it
(last_conversation), and to carry the closed terminal's notify_when waits to the next session
(hand_over_waits).
"""

from __future__ import annotations

import contextlib
import fcntl
import json
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import IO, Any, Protocol, TypeVar

import callbacks
import claude_home
import harness
import hub
from herdr import Snapshot, holds_shell

TAB_TIMEOUT = 15  # as cos: seconds a new tab's program has to show up live
CLAUDE_WAIT = 60  # as cos: seconds a restarted tab has to run Claude Code
STARTING_FOR = TAB_TIMEOUT + CLAUDE_WAIT  # seconds a part cos opened counts as starting
START_WAIT = STARTING_FOR + 15  # seconds a start waits for another start of the same part
LAUNCHER_ENDED = 3  # polls in a row a shell must sit at its prompt: its launcher exited


class Runtime(Protocol):
    """The part of a `cos` command this module needs."""

    herdr: Any
    poll: float

    def say(self, text: str = "") -> None:
        """Write a line of the command's output."""
        ...

    def clock(self) -> float:
        """A monotonic clock."""
        ...

    def sleep(self, seconds: float) -> None:
        """Wait."""
        ...


def hand_over_waits(say: Callable[[str], None], hub_dir: Path, terminal: str, role: str, home: Path,
                    label: str) -> None:
    """A restart closed the manager's terminal: its open waits go to its next session's hub.

    That hub runs in a new terminal, so it would not find them by its own id (callbacks.hand_over).
    """
    try:
        moved = callbacks.hand_over(hub_dir / "waits", terminal, role, home)
    except OSError as exc:
        say(f"{label}: its open waits (notify_when) could not be carried over: {exc}")
        return
    if moved:
        say(f"{label}: carried {moved} open wait(s) (notify_when) over to the restarted session")


def agent_terminals(snap: Snapshot, terms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The terminals that run an agent, not the shell one left behind when it ended.

    A terminal the layout names a coding agent's (`app`) runs one; else hc's `agent` decides, and a
    Herdr that doesn't say (no `agent` field) counts as running one.
    """
    return [t for t in terms if harness.is_agent(t.get("app")) or not holds_shell(snap.live.get(t["terminal"], {}))]


def shells(snap: Snapshot, terms: list[dict[str, Any]]) -> str:
    """The shells hc names in those terminals, for a line of output."""
    names = sorted({str(snap.live.get(t["terminal"], {}).get("agent") or "") for t in terms} - {""})
    return ", ".join(names) or "no agent"


class Starts:
    """One start of a part at a time, across processes: a lock and a "starting" note per part.

    A second `cos run`, restart or fleet start of the same part waits for the first, then finds it
    running instead of opening another beside it. While a start runs, `status` elsewhere says
    "starting", not "holds a shell" (its launcher runs in front of the agent it starts).
    """

    def __init__(self, folder: Callable[[], Path], now: Callable[[], float]) -> None:
        self.folder, self.now = folder, now
        self.holding: set[str] = set()  # the parts whose lock this process holds

    def path(self, key: str, suffix: str = "") -> Path:
        """The note (or with ".lock", the lock) of a part, `<initiative>.<part>`."""
        return self.folder() / "starting" / f"{key}{suffix}"

    def starting(self, key: str) -> bool:
        """Whether another process's start of the part began in the last STARTING_FOR s.

        Not this process's own: it looks before it opens the tab, and acts on what it sees.
        """
        if key in self.holding:
            return False
        try:
            return self.now() - self.path(key).stat().st_mtime < STARTING_FOR
        except OSError:
            return False

    @contextlib.contextmanager
    def one(self, run: Runtime, key: str, label: str) -> Iterator[bool]:
        """Hold the part's lock; False when another start outlasted START_WAIT (it still runs)."""
        if key in self.holding:  # this process holds it already: a nested start
            yield True
            return
        lock = self.path(key, ".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("a+", encoding="utf-8") as fh:
            if not _wait_lock(run, fh, label):
                yield False
                return
            self.holding.add(key)
            with contextlib.suppress(OSError):
                self.path(key).write_text("starting\n", encoding="utf-8")
            try:
                yield True
            finally:
                self.holding.discard(key)
                self.path(key).unlink(missing_ok=True)
                fcntl.flock(fh, fcntl.LOCK_UN)


def _locked(fh: IO[str]) -> bool:
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _wait_lock(run: Runtime, fh: IO[str], label: str) -> bool:
    deadline, told = run.clock() + START_WAIT, False
    while not _locked(fh):
        if run.clock() >= deadline:
            run.say(f"{label}: another start of it is still running after {START_WAIT} s; nothing done")
            return False
        if not told:
            run.say(f"{label}: another start of it is running; waiting for it")
            told = True
        run.sleep(run.poll)
    return True


class Tabbed(Protocol):
    """A part, by the tab it runs in."""

    tab: str


class Spaced(Protocol):
    """An initiative, by its space and its parts."""

    space: str

    @property
    def parts(self) -> Mapping[str, Tabbed]:
        """Its parts by name."""
        ...


def one_space(run: Runtime, ini: Spaced, snap: Snapshot, label: str) -> bool:
    """False, saying which space to close, when more than one space answers to the initiative's.

    By name, or a stack CLI's space by its id: cos would act on the first, which may not be the one
    its manager runs in. When only one of them runs the manager's agent (in its manager tab) and it
    is the one cos finds, go on, naming the extra one.
    """
    space = ini.space
    tab = ini.parts["manager"].tab if "manager" in ini.parts else ""
    twins = [s for s in snap.spaces if space and space in (s.get("name"), s.get("id"))]
    if len(twins) <= 1:
        return True

    def runs_manager(found: dict[str, Any]) -> bool:
        mine = next((t for t in found.get("tabs", []) if t.get("name") == tab), None)
        return bool(tab and agent_terminals(snap, snap.live_terminals(mine)))

    def said(found: dict[str, Any]) -> str:
        tabs = ", ".join(str(t.get("name")) for t in found.get("tabs", [])) or "no tabs"
        agent = f"its {tab} tab runs the manager" if runs_manager(found) else "no manager agent in it"
        return f"{found.get('id')} (named {found.get('name')!r}; tabs: {tabs}; {agent})"

    keep = [s for s in twins if runs_manager(s)]
    extra = [s for s in twins if s not in keep] if len(keep) == 1 else []
    close = "; ".join(f"herdr-app do space.close '{json.dumps({'id': s.get('id')})}'" for s in extra)
    if extra and snap.space(space) is keep[0]:
        run.say(
            f"{label}: {len(twins)} spaces answer to {space!r}; using {said(keep[0])}. "
            f"The extra one: {'; '.join(said(s) for s in extra)}. Close it after a look: {close}"
        )
        return True
    what = (
        f"Close the extra one after a look ({close}), then run this again"
        if extra
        else "Close the one that isn't the initiative's after a look "
        '(herdr-app do space.close \'{"id": "<id>"}\'), then run this again'
    )
    run.say(
        f"{label}: {len(twins)} spaces answer to {space!r}: "
        + "; ".join(said(s) for s in twins)
        + f". cos acts on one space only; nothing done. {what}"
    )
    return False


class Named(Spaced, Protocol):
    """An initiative, by its name, space and parts."""

    name: str


class Startable(Protocol):
    """A part of an initiative.toml, as a start reads it."""

    name: str

    @property
    def in_tab(self) -> bool:
        """Whether it runs in a tab of its own."""
        ...


IniT_contra = TypeVar("IniT_contra", bound=Named, contravariant=True)
PartT = TypeVar("PartT", bound=Startable)


class Starter(Runtime, Protocol[IniT_contra, PartT]):
    """A `cos` command that starts parts."""

    starts: Starts

    def snapshot(self, ini: IniT_contra, parts: list[PartT]) -> Snapshot | None:
        """The window, when a part lives in a tab."""
        ...

    def state(self, ini: IniT_contra, part: PartT, snap: Snapshot | None) -> tuple[str, str]:
        """(running | stopped | unknown, why)."""
        ...

    def start_part(self, ini: IniT_contra, part: PartT, snap: Snapshot | None) -> bool:
        """Start it."""
        ...


def run_part(run: Starter[IniT_contra, PartT], ini: IniT_contra, part: PartT, states: tuple[str, str]) -> bool:
    """Start one part unless it runs (or is starting), under its start lock (Starts).

    `states`: the words for running and unknown.
    """
    label, key = f"{ini.name} {part.name}", f"{ini.name}.{part.name}"
    with run.starts.one(run, key, label) if part.in_tab else contextlib.nullcontext(enter_result=True) as mine:
        if not mine:
            return False
        snap = run.snapshot(ini, [part])
        if snap is not None and not one_space(run, ini, snap, label):
            return False
        state, why = run.state(ini, part, snap)
        if state == states[0]:
            again = f"; to restart it: cos restart {ini.name}" if part.name == "manager" else ""
            run.say(f"{label}: already running ({why}){again}")
            return True
        if state == states[1]:
            run.say(f"{label}: not started, it may be running: {why}")
            return False
        return run.start_part(ini, part, snap)


def trust_home(run: Runtime, home: Path, label: str, env: Mapping[str, str]) -> None:
    """Record Claude Code's trust in an initiative manager's home before it starts.

    The home is passed with --add-dir, and an untrusted one stops the start at a question nobody
    sees (claude_home.py). The initiative's own folder is the owner's to trust: never done here.
    """
    if not (home / ".claude" / "settings.json").is_file():
        return  # no --add-dir (cos's home_args)
    try:
        if claude_home.trust([home], env):
            run.say(f"{label}: recorded Claude Code's trust in its home {home} (it starts with --add-dir there)")
    except OSError as exc:
        run.say(f"{label}: could not record Claude Code's trust in {home} ({exc}); its tab may ask whether to add it")


class Part(Protocol):
    """The part of an initiative.toml part this module reads."""

    tab: str
    folder: Path

    def first_message(self) -> str:
        """Its first prompt: its task, or "Read <prompt> and follow it"."""
        ...


def shell_left(run: Runtime, hub_dir: Path, part: Part, term: str, label: str, env: Mapping[str, str]) -> str:
    """Say its tab holds the shell its agent left; the conversation that last ran there, if known.

    The hook's record for that terminal, when that conversation was held in the part's folder
    (a terminal's record is whatever ran in it last).
    """
    run.say(
        f"{label}: tab {part.tab} holds a shell, not its agent (it ended, or stopped at a prompt): opening it again"
    )
    session = hub.read_session(hub_dir, term, hub.CLAUDE_SESSIONS)
    return session if session and claude_home.has_transcript(part.folder, session, env) else ""


def last_conversation(run: Runtime, part: Part, label: str, env: Mapping[str, str]) -> str:
    """Its last conversation, from Claude Code's transcripts of its folder; "" for none.

    For when nothing running says which: it never registered, its tab is gone, the machine
    restarted.
    """
    session = claude_home.last_session(part.folder, part.first_message(), env)
    if session:
        run.say(f"{label}: its last conversation, from its transcripts in {part.folder}: {session}")
    else:
        run.say(f"{label}: no earlier conversation of it in {part.folder}'s transcripts")
    return session
