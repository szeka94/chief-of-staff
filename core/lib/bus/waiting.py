"""A listener's unread signals, immediate messages, and catch-up digest."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from bus import bookmarks
from bus.bookmarks import Bookmark
from bus.levels import URGENT, BusSettings
from bus.log import Log

_Record = dict[str, object]


@dataclass(frozen=True)
class Waiting:
    """One view of the unread queue and the positions a successful delivery can consume."""

    messages: list[_Record]
    pushable_messages: list[_Record]
    signals: list[_Record]
    pushable_signals: list[_Record]
    events: dict[str, _Record]
    due: bool
    urgent: int
    long_absence: bool
    signals_seq: int
    messages_seq: int
    skipped_signals: tuple[int, ...]
    skipped_messages: tuple[int, ...]


def _seq(record: Mapping[str, object]) -> int:
    value = record["seq"]
    if type(value) is not int:
        raise ValueError("invalid queue sequence")
    return value


def _time(record: Mapping[str, object], field: str) -> float:
    value = record[field]
    if not isinstance(value, (int, float)):
        raise TypeError(f"invalid queue {field}")
    return value


def _signal_order(record: _Record) -> tuple[bool, float]:
    return record.get("level") != URGENT, _time(record, "ts")


def _addressed(record: _Record, listener: str) -> bool:
    cc = record.get("cc")
    return record.get("to") == listener or (isinstance(cc, list) and listener in cc)


def _unread(entries: Sequence[_Record], mark: Bookmark, listener: str) -> tuple[list[_Record], list[_Record]]:
    signals, messages = [], []
    held_signals, held_messages = set(mark.held_signals), set(mark.held_messages)
    for entry in entries:
        kind, seq = entry["type"], _seq(entry)
        if kind == "message" and _addressed(entry, listener):
            if seq > mark.messages or (seq in held_messages and entry.get("kind") == "report"):
                messages.append(entry)
        elif kind == "delivery" and entry.get("to") == listener:
            role = entry.get("role")
            if (role == "briefing" and seq in held_signals) or (
                role in ("owner", "fyi", "briefing") and seq > mark.signals
            ):
                signals.append(entry)
    return signals, messages


def _still_owed(signals: list[_Record], entries: Sequence[_Record], listener: str) -> list[_Record]:
    # A pass or completion retires an unread owner delivery, but not anyone's FYI copy.
    retired: dict[object, int] = {}
    for entry in entries:
        if entry["type"] == "resolve" and entry.get("by") == listener and entry.get("outcome") != "delegated":
            retired[entry["event_id"]] = _seq(entry)
    return [
        row for row in signals
        if row["role"] != "owner" or _seq(row) > retired.get(row["event_id"], 0)
    ]


def _event_index(entries: Sequence[_Record], ids: set[str]) -> dict[str, _Record]:
    return {str(entry["id"]): entry for entry in entries if entry["type"] == "event" and str(entry["id"]) in ids}


def _events(log: Log, signals: Sequence[_Record], entries: Sequence[_Record], start: int) -> dict[str, _Record]:
    ids = {str(entry["event_id"]) for entry in signals}
    events = _event_index(entries, ids)
    missing = ids - events.keys()
    if missing and start > 0:
        events.update(_event_index([entry for entry in log.read() if _seq(entry) <= start], missing))
    return events


def _span(signals: Sequence[_Record]) -> float:
    times = [_time(signal, "ts") for signal in signals]
    return max(times) - min(times) if times else 0.0


def _view(log: Log, mark: Bookmark, listener: str, *, now: float, settings: BusSettings) -> Waiting:
    start = min(mark.signals, mark.messages)
    entries = log.read(start, include_seqs=frozenset(mark.held_signals + mark.held_messages))
    signals, messages = _unread(entries, mark, listener)
    signals = _still_owed(signals, entries, listener)
    signals.sort(key=_signal_order)
    push_signals = [entry for entry in signals if entry.get("role") != "briefing"]
    due = any(_time(entry, "due") <= now for entry in push_signals)
    urgent = sum(entry.get("level") == URGENT for entry in signals)
    return Waiting(
        messages=messages,
        pushable_messages=[entry for entry in messages if entry.get("kind") != "report"],
        signals=signals,
        pushable_signals=push_signals if due else [],
        events=_events(log, signals, entries, start),
        due=due,
        urgent=urgent,
        long_absence=urgent < len(signals) and _span(signals) >= settings.long_absence,
        signals_seq=max(mark.signals, max(map(_seq, signals), default=0)),
        messages_seq=max(mark.messages, max(map(_seq, messages), default=0)),
        skipped_signals=tuple(
            sorted(_seq(entry) for entry in signals if entry.get("role") == "briefing" and _seq(entry) > mark.signals)
        ),
        skipped_messages=tuple(
            _seq(entry) for entry in messages if entry.get("kind") == "report" and _seq(entry) > mark.messages
        ),
    )


def waiting(log: Log, marks_dir: Path, listener: str, *, now: float, settings: BusSettings | None = None) -> Waiting:
    """Inspect unread work without changing either cursor or registering the listener."""
    mark = bookmarks.get(marks_dir, listener, default_seq=log.tail_seq())
    return _view(log, mark, listener, now=now, settings=settings or BusSettings())


def take(log: Log, marks_dir: Path, listener: str, *, now: float, settings: BusSettings | None = None) -> Waiting:
    """Consume the unread queue, including quiet entries, without resolving any claims."""
    bookmarks.ensure(marks_dir, listener, log.tail_seq())
    with bookmarks.lock(marks_dir, listener):
        mark = bookmarks.get(marks_dir, listener)
        view = _view(log, mark, listener, now=now, settings=settings or BusSettings())
        bookmarks.advance(marks_dir, listener, "signals", seq=view.signals_seq, clear_held=True)
        bookmarks.advance(marks_dir, listener, "messages", seq=view.messages_seq, clear_held=True)
    return view


def _role(delivery: Mapping[str, object]) -> str:
    role = str(delivery["role"])
    if role == "owner":
        if delivery.get("dead_letter"):
            return "owner · dead-letter"
        if delivery.get("unsure"):
            return "owner · unsure"
    return role


def _body(event: Mapping[str, object]) -> str:
    labels = event.get("labels")
    label = labels[0] if isinstance(labels, (tuple, list)) and labels else event.get("tag")
    tag = f" [{label}]" if label else ""
    action = f" → {event['action']}" if event.get("action") else ""
    return f"{tag} {event['kind']}: {event['text']}{action}"


def render_signal(delivery: Mapping[str, object], event: Mapping[str, object] | None) -> str:
    """Render a delivery and its event as one signal line."""
    line = f"{str(delivery['level']).upper()} [{delivery['event_id']} · {_role(delivery)}]"
    notes = delivery.get("notes")
    suffix = f" (notes: {' | '.join(map(str, notes))})" if isinstance(notes, (tuple, list)) and notes else ""
    return line + (_body(event) if event is not None else "") + suffix


def digest(
    signals: Sequence[Mapping[str, object]], events: Mapping[str, Mapping[str, object]], *, long_absence: bool
) -> list[str]:
    """Render urgent signals in full and group other catch-up signals by event kind."""
    lines: list[str] = []
    grouped: dict[str, list[str]] = {}
    for delivery in signals:
        ident = str(delivery["event_id"])
        event = events.get(ident)
        if not long_absence or delivery.get("level") == URGENT or event is None:
            lines.append(render_signal(delivery, event))
        else:
            grouped.setdefault(str(event["kind"]), []).append(ident)
    return lines + [f"{kind} ({len(ids)}): {', '.join(ids)}" for kind, ids in sorted(grouped.items())]
