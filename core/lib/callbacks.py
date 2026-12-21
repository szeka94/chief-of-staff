"""Callbacks instead of polling: conditions a session waits for, checked by its hub, not by the agent.

A session registers a wait ("PR acme/shop#12's checks finished", "agent t5 is idle", "shop's parts
run"). Its hub checks each one on its own schedule and, once the condition holds or the wait runs
out, puts one message on the session's own queue, delivered like any other. The checks themselves
(GitHub, Herdr, cos) are passed in, so this module decides only when and what to say.

The open waits are kept in a file per terminal in the hub's runtime folder, so a hub that restarts
in the same terminal (Claude Code restarted or resumed there, the MCP server reconnected) picks them
up again. `cos restart` closes a manager's tab and opens it again, so its terminal changes: the
restart hands the closed terminal's waits over (`hand_over`), kept by the manager's role and home,
and the manager's next hub takes them when it registers (`Waits.adopt`). A tab that just closes
hands nothing over: its waits end with it. A wait past its time when it is picked up is checked
once more, then given up.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

CHECKS_DONE, AGENT_IDLE, STACK_RUNNING = "checks_done", "agent_idle", "stack_running"
EVERY = {CHECKS_DONE: 60.0, AGENT_IDLE: 5.0, STACK_RUNNING: 15.0}  # seconds between two checks
MINUTES, MAX_MINUTES = 60, 24 * 60
MAX_WAITS = 20  # per session: more is a loop in disguise
GIVE_UP = 3  # failed checks in a row that end a wait
PR = re.compile(r"(?:https://github\.com/)?([\w.-]+/[\w.-]+)(?:#|/pull/)(\d+)/?")
_PENDING_RUN = {"QUEUED", "IN_PROGRESS", "PENDING", "WAITING", "REQUESTED"}
_PENDING_STATE = {"PENDING", "EXPECTED"}
_GOOD = {"SUCCESS", "NEUTRAL", "SKIPPED"}

HANDOFF = "handoff"  # in the waits folder: a restarted manager's waits, until its next hub takes them
Check = Callable[[str], "str | None"]  # target -> what happened, or None while it hasn't yet


@dataclass
class Wait:
    """One registered condition and when to look at it next."""

    ident: str
    when: str
    target: str
    note: str
    until: float
    next_check: float
    failures: int = 0


@dataclass
class Waits:
    """A session's open waits; thread-safe, since the hub checks them beside its tool calls."""

    waits: dict[str, Wait] = field(default_factory=dict)
    count: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)
    path: Path | None = None  # where they are kept between two hubs in the same terminal

    @classmethod
    def kept(cls, path: Path) -> Waits:
        """The waits an earlier hub in this terminal left at `path`; none when it is missing or unreadable."""
        waits = cls(path=path)
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
            for row in rows:
                wait = Wait(**{k: row[k] for k in Wait.__dataclass_fields__ if k in row})
                waits.waits[wait.ident] = wait
        except (OSError, ValueError, TypeError, KeyError):
            return cls(path=path)
        waits.count = max((int(i[1:]) for i in waits.waits if i[1:].isdigit()), default=0)
        return waits

    def _keep(self) -> None:
        """Write the open waits (under the lock); the file goes when none are left."""
        if self.path is None:
            return
        try:
            if not self.waits:
                self.path.unlink(missing_ok=True)
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.tmp")
            tmp.write_text(json.dumps([asdict(w) for w in self.waits.values()]), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass  # the waits still hold in memory; only a restart would lose them

    def merge(self, carried: list[Wait]) -> int:
        """Take waits another hub kept; how many came in.

        Their ids stay unless one is taken here; a wait for the same thing, or one past the limit,
        is left out.
        """
        with self.lock:
            taken = 0
            for wait in carried:
                if len(self.waits) >= MAX_WAITS or any(
                    (w.when, w.target) == (wait.when, wait.target) for w in self.waits.values()
                ):
                    continue
                if wait.ident in self.waits or not wait.ident[1:].isdigit():
                    wait.ident = f"w{self.count + 1}"
                self.count = max(self.count, int(wait.ident[1:]))
                self.waits[wait.ident] = wait
                taken += 1
            if taken:
                self._keep()
            return taken

    def adopt(self, path: Path) -> int:
        """Take the waits a restart handed over at `path` (see hand_over); how many."""
        if not path.is_file():
            return 0
        taken = self.merge(list(Waits.kept(path).waits.values()))
        path.unlink(missing_ok=True)
        return taken

    def add(self, when: str, target: str, note: str, *, now: float, minutes: int) -> Wait:
        """Register a wait; refuses a duplicate or too many."""
        with self.lock:
            same = next((w for w in self.waits.values() if (w.when, w.target) == (when, target)), None)
            if same is not None:
                raise ValueError(f"already waiting for that ({same.ident})")
            if len(self.waits) >= MAX_WAITS:
                raise ValueError(f"{MAX_WAITS} waits are open: cancel one first")
            self.count += 1
            wait = Wait(f"w{self.count}", when, target, note, now + minutes * 60, now)
            self.waits[wait.ident] = wait
            self._keep()
            return wait

    def cancel(self, ident: str) -> Wait:
        """Drop a wait by id."""
        with self.lock:
            if ident not in self.waits:
                raise ValueError(f"no open wait {ident!r}")
            gone = self.waits.pop(ident)
            self._keep()
            return gone

    def due(self, now: float) -> list[Wait]:
        """The waits to look at now."""
        with self.lock:
            return [w for w in self.waits.values() if w.next_check <= now]

    def listing(self, now: float) -> list[str]:
        """One line per open wait."""
        with self.lock:
            return [
                f"{w.ident}: {w.when} {w.target} · gives up in {max(0, int((w.until - now) // 60))} min"
                for w in self.waits.values()
            ]

    def settle(self, wait: Wait, now: float, outcome: str | None) -> tuple[str, str] | None:
        """Close the wait when it is met or out of time: (title, body) of the message to send."""
        with self.lock:
            if wait.ident not in self.waits:
                return None  # cancelled meanwhile
            if outcome is None and now < wait.until:
                wait.next_check = now + EVERY[wait.when]
                return None
            del self.waits[wait.ident]
            self._keep()
        then = f"\n\nYou asked to be told, then: {wait.note}" if wait.note else ""
        if outcome is None:
            title = f"gave up waiting: {wait.when} {wait.target}"
            return title, f"The wait {wait.ident} ran out of time; the condition never held.{then}"
        return f"{wait.when} {wait.target}", outcome + then

    def failed(self, wait: Wait, now: float, why: str) -> tuple[str, str] | None:
        """A check that couldn't run: retry, and give up after three in a row."""
        with self.lock:
            if wait.ident not in self.waits:
                return None
            wait.failures += 1
            if wait.failures < GIVE_UP:
                wait.next_check = now + EVERY[wait.when]
                return None
            del self.waits[wait.ident]
            self._keep()
        return f"stopped waiting: {wait.when} {wait.target}", f"Its check failed three times: {why}"


def handoff_path(folder: Path, role: str, home: Path) -> Path:
    """Where a restarted manager's waits are kept for its next hub, in the waits `folder`.

    One place per role and home, which stay the same across `cos restart` while the terminal changes.
    """
    digest = hashlib.sha256(f"{role}\0{Path(home).resolve()}".encode()).hexdigest()[:16]
    return folder / HANDOFF / digest


def hand_over(folder: Path, terminal: str, role: str, home: Path) -> int:
    """Carry a closed terminal's open waits to its manager's next hub (`cos restart`); how many.

    Merged with any an earlier restart left there that no hub took yet (one that failed to start).
    """
    source = folder / terminal
    if not re.fullmatch(r"[A-Za-z0-9_-]+", terminal) or not source.is_file():
        return 0
    waits = Waits.kept(source).waits
    taken = Waits.kept(handoff_path(folder, role, home)).merge(list(waits.values())) if waits else 0
    source.unlink(missing_ok=True)
    return taken


def run_pass(waits: Waits, checks: Mapping[str, Check], now: float) -> list[tuple[str, str]]:
    """Check every due wait once; the messages to deliver."""
    out = []
    for wait in waits.due(now):
        try:
            message = waits.settle(wait, now, checks[wait.when](wait.target))
        except (OSError, RuntimeError, ValueError) as exc:
            message = waits.failed(wait, now, str(exc))
        if message is not None:
            out.append(message)
    return out


def pr_target(target: str) -> tuple[str, str]:
    """owner/repo#12 or a pull request URL -> (owner/repo, number)."""
    found = PR.fullmatch(target.strip())
    if found is None:
        raise ValueError(f"{target!r}: give a pull request as owner/repo#12 or its URL")
    return found[1], found[2]


def checks_outcome(view: str) -> str | None:
    """From `gh pr view --json state,statusCheckRollup`: a summary once no check is pending."""
    data = json.loads(view)
    state = str(data.get("state", "")).upper()
    rollup = data.get("statusCheckRollup") or []
    if state in ("MERGED", "CLOSED"):
        return f"The pull request is {state.lower()}."
    if not rollup:
        return None  # its checks haven't started yet
    passed, failed, pending = [], [], []
    for check in rollup:
        name = str(check.get("name") or check.get("context") or "?")
        status = str(check.get("status") or "").upper()
        result = str(check.get("conclusion") or check.get("state") or "").upper()
        if status in _PENDING_RUN or (not status and result in _PENDING_STATE) or (status and not result):
            pending.append(name)
        elif result in _GOOD:
            passed.append(name)
        else:
            failed.append(f"{name} ({result.lower() or 'no result'})")
    if pending:
        return None
    text = f"Its checks finished: {len(passed)} passed, {len(failed)} failed."
    return text + (" Failed: " + ", ".join(failed) + "." if failed else "")
