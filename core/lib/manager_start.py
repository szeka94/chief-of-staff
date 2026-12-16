"""Start the manager when none runs.

One path for `cos start --manager`, `cos restart --manager` when its tab is gone, the launcher
(bin/manager) and the top bar's manager chip (core/herdr/manager-chip). It is always a fresh session
with its first message (MANAGER_TASK), never a resumed one: the session-start skill picks up from
the records (docs/design/cos-cli.md, "Starting the manager").

The command returns at once. The start runs in a process of its own (`--detached`), so whoever asked
(a mod, the launcher, an agent's shell) may go away. While it runs, `restart/manager.pid` in the
hub's folder names it; when it ends, `restart/manager.json` says how it went; its output is in
`restart/manager.log`. A restart of the manager names itself there too while it runs. `--status`
reads them, and Herdr, for the chip.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Callable, Protocol

import harness
import hub
import instance
from herdr import Herdr, Snapshot, clean_env
from initiative import Initiative, Part
from place import Place

LABEL = hub.MANAGER_SPACE  # "👑 manager", as cos restart says it
PID = "manager.pid"
RESULT = "manager.json"
LOG = "manager.log"
TAIL = 4096  # how much of the log's end --status reads for its last line


class Command(Protocol):
    """What the start needs of cos (core/bin/cos.py's Cos)."""

    home: Path
    detached: bool
    spawn: Callable[[list[str], dict[str, str], Path], int | None]

    @property
    def place(self) -> Place:
        """The portfolio's Herdr and hub resources."""
        ...

    @property
    def herdr(self) -> Herdr:
        """The Herdr client for those resources."""
        ...

    def say(self, text: str) -> None:
        """Tell the caller."""
        ...

    def restart_target(self, name: str | None, words: list[str]) -> tuple[Initiative, Part, list[str], Path] | None:
        """(initiative, part, argv, home) of the manager, as bin/manager starts it."""
        ...

    def start_claude(self, ini: Initiative, part: Part, argv: list[str]) -> tuple[bool, str]:
        """Open the part's tab and wait for Claude Code: (True, "") or (False, why)."""
        ...

    def keep_place(self, ini: Initiative, part: Part, label: str, place: int) -> None:
        """Put the tab back where it belongs once it runs."""
        ...

    def end_old_watch(self, home: Path, label: str) -> None:
        """End a signal watch a closed session left running."""
        ...


def folder(at: Place) -> Path:
    """Where the start keeps its pid, result and log: beside cos restart's logs."""
    return instance.hub_dir(at) / "restart"


def running(snap: Snapshot) -> str:
    """The terminal the manager's agent runs in (its tab, in its space), or "".

    A shell left in the tab after Claude Code ended doesn't count.
    """
    for term in snap.live_terminals(snap.tab(hub.MANAGER_SPACE, hub.MANAGER_TAB)):
        agent = snap.live.get(term["terminal"], {}).get("agent", harness.AGENT_NAMES["claude"])
        if harness.is_agent(agent):
            return str(term["terminal"])
    return ""


def pid_alive(pid: int) -> bool:
    """Whether a process with this pid runs (one of another user's counts too)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def in_flight(where: Path, alive: Callable[[int], bool] = pid_alive) -> int:
    """The pid of a start or restart of the manager running now, or 0."""
    try:
        pid = int((where / PID).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0
    return pid if pid > 0 and alive(pid) else 0


@contextlib.contextmanager
def marked(where: Path, pid: int) -> Iterator[None]:
    """`restart/manager.pid` names this process while it starts or restarts the manager."""
    where.mkdir(parents=True, exist_ok=True)
    path = where / PID
    path.write_text(f"{pid}\n", encoding="utf-8")
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            if path.read_text(encoding="utf-8").strip() == str(pid):
                path.unlink()


def start(cos: Command, command: Sequence[str]) -> int:
    """`cos start --manager`: hand the start to a process of its own and return.

    That process (`--detached`) starts it here. Nothing is started while the manager runs or a
    start is under way.
    """
    where = folder(cos.place)
    if cos.detached:
        with marked(where, os.getpid()):
            ok, why = start_here(cos)
            where.mkdir(parents=True, exist_ok=True)
            (where / RESULT).write_text(json.dumps({"ok": ok, "why": why}) + "\n", encoding="utf-8")
        return 0 if ok else 1
    if cos.herdr.available():
        term = running(cos.herdr.snapshot())
        if term:
            cos.say(f"{LABEL}: running already (terminal {term}); nothing to start")
            return 0
    pid = in_flight(where)
    if pid:
        cos.say(f"{LABEL}: a start is under way already (pid {pid}); log: {where / LOG}")
        return 0
    with contextlib.suppress(OSError):
        (where / RESULT).unlink()
    child = cos.spawn(
        [*command, "start", "--manager", "--detached"],
        clean_env({"MANAGER_HOME": str(cos.home)}, at=cos.place),
        where / LOG,
    )
    if isinstance(child, int):  # named at once, so a second click finds it under way
        where.mkdir(parents=True, exist_ok=True)
        (where / PID).write_text(f"{child}\n", encoding="utf-8")
    cos.say(f"{LABEL}: starting a fresh session in the background; log: {where / LOG}")
    return 0


def start_here(cos: Command) -> tuple[bool, str]:
    """Open the manager's tab (its space too, when gone) with a fresh session: (ok, why not)."""
    target = cos.restart_target(None, [])
    if target is None:  # never for the manager: it takes no words
        return False, "no manager to start"
    ini, part, argv, home = target
    if not cos.herdr.available():
        why = "herdr-app and hc aren't on PATH"
        cos.say(f"{LABEL}: not started: {why}")
        return False, why
    term = running(cos.herdr.snapshot())
    if term:
        cos.say(f"{LABEL}: running already (terminal {term}); nothing to start")
        return True, ""
    cos.end_old_watch(home, LABEL)
    cos.say(f"{LABEL}: starting a fresh session")
    ok, why = cos.start_claude(ini, part, argv)
    if not ok:
        cos.say(f"{LABEL}: not started: {why}")
        return False, why
    cos.keep_place(ini, part, LABEL, 1)
    return True, ""


def last_line(log: Path) -> str:
    """The last line the newest run wrote, "" when there is none."""
    try:
        with log.open("rb") as fh:
            fh.seek(max(0, fh.seek(0, os.SEEK_END) - TAIL))
            text = fh.read().decode("utf-8", "replace")
    except OSError:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "" if not lines or lines[-1].startswith("--- ") else lines[-1]


def status(cos: Command) -> dict[str, Any]:
    """For the chip: running, starting or down.

    Running says its terminal; starting, a start or restart under way; down, whether the last
    start failed, and why.
    """
    where = folder(cos.place)
    out: dict[str, Any] = {"log": str(where / LOG)}
    if cos.herdr.available():
        term = running(cos.herdr.snapshot())
        if term:
            return {**out, "state": "running", "terminal": term}
    pid = in_flight(where)
    if pid:
        return {**out, "state": "starting", "pid": pid, "line": last_line(where / LOG)}
    try:
        result = json.loads((where / RESULT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result = {}
    failed = isinstance(result, dict) and result.get("ok") is False
    return {
        **out,
        "state": "down",
        "failed": failed,
        "why": str(result.get("why", "")) if failed else "",
        "line": last_line(where / LOG),
    }
