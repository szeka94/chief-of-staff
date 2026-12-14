"""Deliver a session's unread bus work, keeping a failed push queued."""

from __future__ import annotations

import fcntl
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from bus import bookmarks, waiting
from bus.levels import BusSettings
from bus.listeners import MANAGER, OWNER
from bus.log import Log

_Record = Mapping[str, object]
_Raise = Callable[[_Record, _Record], None]


@dataclass(frozen=True)
class ConnectorHooks:
    """The session's live channel, Attention adapter, and heartbeat identity."""

    push: Callable[[str, dict[str, str]], None]
    raise_attention: _Raise
    pid: int
    terminal: str
    hub_mode: str


@contextmanager
def claim_lock(bus_dir: Path) -> Iterator[None]:
    """Serialize claim replay and all resulting appends across service and hub processes."""
    bus_dir.mkdir(parents=True, exist_ok=True)
    with (bus_dir / "claims.lock").open("ab") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def drain_attention(log: Log, marks_dir: Path, raise_attention: _Raise, *, through: int | None = None) -> int:
    """Raise pending owner deliveries once, optionally stopping at a synchronous handoff."""
    with bookmarks.lock(marks_dir, OWNER):
        cursor = bookmarks.get(marks_dir, OWNER).signals
        if through is not None and through <= cursor:
            return 0
        records = log.read()
        events = {row["id"]: row for row in records if row["type"] == "event"}
        count = 0
        for row in records:
            seq = cast(int, row["seq"])
            if through is not None and seq > through:
                break
            if seq > cursor and row.get("to") == OWNER and row.get("role") == "attention":
                raise_attention(row, events[row["event_id"]])
                bookmarks.advance(marks_dir, OWNER, "signals", seq=seq)
                count += 1
        return count


def render_message(entry: _Record) -> str:
    """Show a log message without modifying the mailbox or spool."""
    head = f"{entry['kind']} from {entry['from']}"
    if title := entry.get("title"):
        head += f": {title}"
    file = f"\n\n(record: {entry['file']})" if entry.get("file") else ""
    return f"{head}\n\n{entry['body']}{file}"


class Connector:
    """One session's delivery passes over an install-owned listener queue."""

    def __init__(
        self,
        bus_dir: Path,
        listener: str,
        *,
        clock: Callable[[], float],
        settings: BusSettings,
        hooks: ConnectorHooks | None = None,
    ) -> None:
        self.log = Log(bus_dir / "log", clock)
        self.marks_dir, self.listeners_dir = bus_dir / "bookmarks", bus_dir / "listeners"
        self.listener, self.clock, self.settings, self.hooks = listener, clock, settings, hooks

    def heartbeat(self) -> None:
        """Register at the tail on first use and publish this session's liveness."""
        bookmarks.ensure(self.marks_dir, self.listener, self.log.tail_seq())
        if self.hooks is not None:
            beat = bookmarks.Heartbeat(self.hooks.pid, self.clock(), self.hooks.terminal, self.hooks.hub_mode)
            bookmarks.write_heartbeat(self.listeners_dir, self.listener, beat)

    def close(self) -> None:
        """Withdraw liveness without touching unread work."""
        if self.hooks is not None:
            bookmarks.remove_heartbeat(self.listeners_dir, self.listener)

    def pass_once(self) -> int:
        """Publish liveness and deliver unread messages, due signals, and manager handoffs."""
        self.heartbeat()
        hooks = self.hooks
        if hooks is None:
            return 0
        with bookmarks.lock(self.marks_dir, self.listener):
            view = waiting.waiting(self.log, self.marks_dir, self.listener, now=self.clock(), settings=self.settings)
            self._push_messages(view, hooks)
            self._push_signals(view, hooks)
        count = sum(isinstance(row.get("from"), str) for row in view.pushable_messages) + len(view.pushable_signals)
        if self.listener == MANAGER:
            count += drain_attention(self.log, self.marks_dir, hooks.raise_attention)
        return count

    def _push_messages(self, view: waiting.Waiting, hooks: ConnectorHooks) -> None:
        # Structured hub messages are already delivered by the mailbox or durable spool.
        # Only the original bus wire (a string sender) is owed by this connector.
        messages = [entry for entry in view.pushable_messages if isinstance(entry.get("from"), str)]
        for entry in messages:
            hooks.push(
                render_message(entry),
                {
                    "sender": str(entry["from"]),
                    "kind": str(entry["kind"]),
                    "listener": self.listener,
                    "message_id": str(entry["id"]),
                },
            )
            seq = view.messages_seq if entry is view.pushable_messages[-1] else cast(int, entry["seq"])
            held = [quiet for quiet in view.skipped_messages if quiet <= seq]
            bookmarks.advance(self.marks_dir, self.listener, "messages", seq=seq, add_held=held)

    def _push_signals(self, view: waiting.Waiting, hooks: ConnectorHooks) -> None:
        batch = view.pushable_signals
        if not batch:
            return
        lines = waiting.digest(batch, view.events, long_absence=view.long_absence)
        hooks.push(
            "\n".join(lines),
            {
                "sender": "signals",
                "kind": "signals",
                "listener": self.listener,
                "event_ids": ",".join(str(row["event_id"]) for row in batch),
                "owned_ids": ",".join(str(row["event_id"]) for row in batch if row["role"] == "owner"),
            },
        )
        bookmarks.advance(self.marks_dir, self.listener, "signals", seq=view.signals_seq, add_held=view.skipped_signals)
