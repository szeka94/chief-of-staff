"""Loop watch configuration, read-only probes, and changes worth reporting."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Protocol, TypedDict, cast

FILE = "initiative.toml"
DEFAULT_WAITING_AFTER = 60
_PROBE_TIMEOUT = 5
_PROCESS = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")
_STATUSES = frozenset({"running", "starting", "waiting", "off", "stopped", "down", "disabled"})
_STARTING = frozenset({"pending", "launching", "restarting", "starting"})
_QUIET = frozenset({"down", "disabled", "stopped"})
_KINDS = {"waiting": "loop_waiting", "off": "loop_off"}


@dataclass(frozen=True)
class Loop:
    """The probe and startup grace period for one named process."""

    socket: str = ""
    gate: str = ""
    waiting_after: int | None = None
    check: tuple[str, ...] = ()


class LoopState(TypedDict):
    """JSON-compatible state kept in the watch's own source memory."""

    issue: str
    starting_since: float | None


def _nonempty(value: object, key: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{key} must be a nonempty string")
    return value.strip()


def _entry(raw: object) -> Loop:
    if not isinstance(raw, dict):
        raise TypeError("must be a table")
    unknown = raw.keys() - {"socket", "gate", "waiting_after", "check"}
    if unknown:
        raise ValueError(f"unknown keys: {', '.join(sorted(unknown))}")
    if "check" in raw:
        if len(raw) != 1:
            raise ValueError("check cannot be combined with socket, gate or waiting_after")
        argv = shlex.split(_nonempty(raw["check"], "check"))
        if not argv or not argv[0]:
            raise ValueError("check needs a command")
        return Loop(check=tuple(argv))
    socket = _nonempty(raw.get("socket"), "socket")
    gate = _nonempty(raw["gate"], "gate") if "gate" in raw else ""
    if gate and not _PROCESS.fullmatch(gate):
        raise ValueError("gate must be a process name")
    wait = raw.get("waiting_after", DEFAULT_WAITING_AFTER)
    if isinstance(wait, bool) or not isinstance(wait, int) or wait <= 0:
        raise ValueError("waiting_after must be a positive number of seconds")
    return Loop(socket, gate, wait)


def parse(raw: object) -> tuple[dict[str, Loop], list[str]]:
    """Validate the loops table without running probes or looking for sockets."""
    if not isinstance(raw, dict):
        return {}, ["loops must be a table"]
    entries: dict[str, Loop] = {}
    problems = []
    for name, value in raw.items():
        if not _PROCESS.fullmatch(name):
            problems.append(f"loops.{name}: use letters, digits, - and _; do not start with -")
            continue
        try:
            entries[name] = _entry(value)
        except (TypeError, ValueError) as exc:
            problems.append(f"loops.{name}: {exc}")
    return entries, problems


class _Scoped(Protocol):
    @property
    def scope(self) -> str: ...


def read(path: Path) -> tuple[dict[str, Loop], list[str]]:
    """Read the loops table from a specific initiative file, ignoring other settings."""
    # Use the existing parsers at a typed boundary; they are legacy modules.
    loads = cast(Callable[[str], dict[str, object]], import_module("toml_lite").loads)
    return parse(loads(path.read_text(encoding="utf-8")).get("loops", {}))


def configured(home: Path) -> tuple[str, dict[str, Loop]]:
    """Return loop entries only for an initiative manager with a valid table in its own home."""
    if not (home / FILE).is_file():
        return "", {}
    try:
        load = cast(Callable[[Path], _Scoped], import_module("instance").load)
        scope = load(home).scope
        if scope:
            entries, problems = read(home / FILE)
            if not problems:
                return scope, entries
    except (OSError, ValueError):
        pass
    return "", {}


def source_enabled(path: Path, core: Path, home: Path | None) -> bool:
    """Gate just the bundled loop source, leaving local overrides and other files alone."""
    if path.resolve() != (core / "sources" / "initiative_loops.py").resolve():
        return True
    return home is not None and bool(configured(home)[1])


def _processes(output: str) -> dict[str, str]:
    try:
        rows = json.loads(output)
        if isinstance(rows, list):
            return {row["name"]: row["status"].casefold() for row in rows if isinstance(row["name"], str)}
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    raise ValueError("process-compose did not return a process list")


class Probes:
    """Read status on behalf of one poll, sharing the process list for each socket."""

    def __init__(self, home: Path, env: Mapping[str, str]) -> None:
        self.home = home
        self.env = env
        self._stacks: dict[Path, dict[str, str] | None] = {}

    def _run(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                argv,
                cwd=self.home,
                env=self.env,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=_PROBE_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError("loop probe could not run or timed out") from None

    def _stack(self, socket: Path, argv: list[str]) -> dict[str, str] | None:
        if socket not in self._stacks:
            result = self._run([*argv, "process", "list", "--output", "json"])
            if result.returncode == 0:
                self._stacks[socket] = _processes(result.stdout)
            elif not socket.exists() or "connection refused" in result.stderr.casefold():
                self._stacks[socket] = None
            else:
                raise RuntimeError("process-compose could not list the stack's processes")
        return self._stacks[socket]

    def _check(self, argv: Sequence[str]) -> str:
        result = self._run(argv)
        status = result.stdout.strip()
        if result.returncode or status not in _STATUSES:
            raise ValueError("loop check must exit successfully and print a single known state")
        return status

    def status(self, name: str, loop: Loop) -> str:
        """Observe a loop, checking for intended stops before reporting a fault."""
        if loop.check:
            return self._check(loop.check)
        socket = self.home / loop.socket
        argv = ["process-compose", "--use-uds", "--unix-socket", str(socket)]
        stack = self._stack(socket, argv)
        if stack is None:
            return "down"
        status = stack.get(name)
        if status in ("running", "disabled"):
            return status
        if status is not None:
            result = self._run([*argv, "process", "logs", name, "--tail", "1"])
            lines = result.stdout.rstrip().splitlines()
            if result.returncode == 0 and lines and "[stop]" in lines[-1]:
                return "stopped"
        if status in _STARTING or (loop.gate and stack.get(loop.gate) not in ("running", "completed")):
            return "starting"
        return "off"


def change(status: str, before: LoopState, *, now: float, waiting_after: int | None) -> tuple[str, LoopState]:
    """Return the new signal kind, if any, and the state to keep for the next poll."""
    since = before["starting_since"] if status == "starting" else None
    if status == "starting" and waiting_after is not None:
        since = now if since is None else min(now, since)
        if now - since >= waiting_after:
            status = "waiting"
    issue = before["issue"]
    kind = ""
    if status in _KINDS and status != issue:
        issue, kind = status, _KINDS[status]
    elif status == "running" and issue:
        issue, kind = "", "loop_back"
    elif status in _QUIET:
        issue = ""
    return kind, {"issue": issue, "starting_since": since}
