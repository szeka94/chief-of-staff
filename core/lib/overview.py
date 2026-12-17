"""An initiative's declared parts, observed status, and configuration problems."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from bus import claims, waiting
from bus.levels import BusSettings
from bus.listeners import im
from bus.log import Log
from message_queue import MessageQueue
from specialists import registry, store


@dataclass(frozen=True)
class PartStatus:
    """One declared part and what is known about its state."""

    name: str
    kind: str
    state: str
    why: str


@dataclass(frozen=True)
class BusCounts:
    """Unread work and owned events still awaiting resolution."""

    waiting: int
    urgent: int
    opened: int


@dataclass(frozen=True)
class Overview:
    """A snapshot of an initiative that needs no further probes to display."""

    name: str
    parts: tuple[PartStatus, ...]
    problems: tuple[str, ...]
    sessions: tuple[tuple[str, str], ...] = ()
    specialists: tuple[str, ...] = ()
    bus: BusCounts | None = None
    messages: int | None = None
    space: str = ""

    @property
    def running(self) -> int:
        """Count the declared parts known to be running."""
        return sum(part.state == "running" for part in self.parts)

    def with_bus(self, counts: BusCounts) -> Overview:
        """Include the bus counts in this initiative snapshot."""
        return replace(self, bus=counts)

    def with_messages(self, count: int) -> Overview:
        """Include the unread message count separately from any signals."""
        return replace(self, messages=count)

    def with_space(self, count: str) -> Overview:
        """Include a count of the space's tabs and the agents in it that need the owner."""
        return replace(self, space=count)

    def lines(self, *, detailed: bool) -> list[str]:
        """Show a summary, with individual part states and problems when requested."""
        unknown = sum(part.state == "unknown" for part in self.parts)
        counts = f"{self.running}/{len(self.parts)} running"
        if unknown:
            counts += f" ({unknown} unknown)"
        health = f"{len(self.problems)} problem(s) in initiative.toml" if self.problems else "ok"
        lines = [f"{self.name} · {counts} · {health}"]
        if self.bus is not None:
            bus = self.bus
            events = "event" if bus.opened == 1 else "events"
            lines[0] += f" · {bus.waiting} waiting ({bus.urgent} urgent) · {bus.opened} open {events}"
        if self.messages is not None:
            lines[0] += f" · {self.messages} messages waiting"
        if self.space:
            lines[0] += f" · space: {self.space}"
        if self.specialists:
            lines.append(f"{self.name} · specialists: " + " · ".join(self.specialists))
        if detailed:
            lines.extend(f"  {part.name}: {part.state} ({part.kind}, {part.why})" for part in self.parts)
            lines.extend(f"  {tab}: session id: {session}" for tab, session in self.sessions)
            lines.extend(f"  - {problem}" for problem in self.problems)
        return lines


def overview(
    name: str,
    declared: Mapping[str, str],
    problems: Iterable[str],
    states: Mapping[str, tuple[str, str]],
    *,
    sessions: Iterable[tuple[str, str]] = (),
    specialists: Iterable[str] = (),
) -> Overview:
    """Combine declared names and kinds, config problems, observed states, and known sessions."""
    parts = tuple(
        PartStatus(part, kind, *states.get(part, ("unknown", "not checked"))) for part, kind in declared.items()
    )
    return Overview(name, parts, tuple(problems), tuple(sessions), tuple(specialists))


def specialist_status(home: Path, name: str, *, user_home: Path) -> tuple[str, ...]:
    """Show the initiative's recorded interfaces without running any checks."""
    ref = store.HomeRef.for_initiative(name)
    folder = store.home_specialists_dir(home, ref)
    result = []
    for path in sorted(folder.glob("*/onboarding.json")):
        cls = path.parent.name
        available = registry.availability(home, ref, cls, user_home=user_home)
        result.append(f"{cls} ok" if available.ok else f"{cls} unavailable ({available.reason})")
    return tuple(result)


def initiative_waiting(
    home: Path, initiative: str, *, now: float, settings: BusSettings, include_messages: bool = True,
) -> BusCounts:
    """Read unread queue counts and open claims without advancing the initiative's cursors."""
    folder = home / ".signals" / "bus"
    log = Log(folder / "log", lambda: now)
    listener = im(initiative)
    queue = waiting.waiting(log, folder / "bookmarks", listener, now=now, settings=settings)
    opened = sum(claim.owner == listener for claim in claims.state(log.read()).values())
    messages = len(queue.messages) if include_messages else 0
    return BusCounts(messages + len(queue.signals), queue.urgent, opened)


def message_count(queue: MessageQueue, listener: str) -> int:
    """Count unread messages for a listener, including reports but not dead letters."""
    return len(queue.unread(listener))


def worker_messages(queue: MessageQueue, initiative: str | None) -> list[str]:
    """Show waiting work addressed to recorded workers, even without a terminal."""
    counts = queue.recorded_waiting(initiative)
    return [f"worker {session} · {count} messages waiting" for session, count in counts.items()]


def open_task_lines(queue: MessageQueue, initiative: str | None) -> list[str]:
    """Show unresolved document tasks, including those addressed to workers."""
    briefs = queue.home.resolve() / "initiatives" / (initiative or "") / "briefs"
    return [
        f"{row['to']} · open task: {row['title'] or row['body']} ({row['file']})"
        for row in queue.open_tasks()
        if initiative is None or Path(str(row["file"])).is_relative_to(briefs)
    ]
