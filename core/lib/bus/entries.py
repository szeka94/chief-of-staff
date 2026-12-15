"""Build and check the wire records shared by the bus and message log."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite

from bus.event import Event, check_facts, to_record
from bus.levels import LEVELS
from bus.listeners import MANAGER, OWNER, is_valid

ENTRY_TYPES = ("event", "delivery", "resolve", "message", "drop", "dead", "source")
_ATTENTION_KINDS = ("review", "approve", "merge", "error", "question", "decision")
_OUTCOMES = ("handled", "delegated", "passed")


@dataclass(frozen=True)
class EventTrace:
    """Classification fields attached to an event before it is logged."""

    labels: tuple[str, ...] = ()
    classified_by: str = "source"
    confidence: float = 1.0
    steps: tuple[str, ...] = ()
    unsure_at: str | None = None
    drop_refused: bool = False
    cost_ms: float = 0


@dataclass(frozen=True)
class DeliverySpec:
    """One recipient's delivery, with the remaining chain for an owner."""

    event_id: str
    to: str
    role: str
    level: str
    due: float
    chain: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    unsure: bool = False
    dead_letter: bool = False
    attention_kind: str = "decision"


@dataclass(frozen=True)
class ResolveSpec:
    """A current owner's disposition of an event."""

    event_id: str
    by: str
    outcome: str
    note: str = ""
    next_owner: str | None = None


@dataclass(frozen=True)
class MessageSpec:
    """A message and its routing fields, independent of signal ownership."""

    id: str
    sender: str
    from_role: str
    initiative: str
    to: str
    kind: str
    title: str
    body: str
    cc: tuple[str, ...] = ()
    file: str = ""
    re: str = ""


def _record(kind: str, ts: float, fields: Mapping[str, object]) -> dict[str, object]:
    entry = {**fields, "type": kind, "ts": ts}
    validate_entry(entry)
    return entry


def make_event(event: Event, trace: EventTrace | None = None) -> dict[str, object]:
    """Build an append-ready event with its classification trace."""
    trace = trace if trace is not None else EventTrace()
    return _record(
        "event", event.ts, {**to_record(event), **vars(trace), "labels": list(trace.labels), "steps": list(trace.steps)}
    )


def make_delivery(spec: DeliverySpec, ts: float) -> dict[str, object]:
    """Build an append-ready delivery; only Attention carries an Attention kind."""
    fields = {**vars(spec), "chain": list(spec.chain), "notes": list(spec.notes)}
    if spec.role != "attention":
        del fields["attention_kind"]
    return _record("delivery", ts, fields)


def make_resolve(spec: ResolveSpec, ts: float) -> dict[str, object]:
    """Build an append-ready resolution."""
    fields = dict(vars(spec))
    if spec.next_owner is None:
        del fields["next_owner"]
    return _record("resolve", ts, fields)


def make_message(spec: MessageSpec, ts: float) -> dict[str, object]:
    """Build an append-ready message with the wire key 'from'."""
    fields = {**vars(spec), "cc": list(spec.cc)}
    fields["from"] = fields.pop("sender")
    return _record("message", ts, fields)


def make_drop(event_id: str, path: str, reason: str, classified_by: str, *, ts: float) -> dict[str, object]:
    """Record the decision to drop a non-urgent event."""
    return _record("drop", ts, {"event_id": event_id, "path": path, "reason": reason, "classified_by": classified_by})


def make_dead(event_id: str, reason: str, detail: str, *, ts: float) -> dict[str, object]:
    """Record why normal routing could not deliver an event."""
    return _record("dead", ts, {"event_id": event_id, "reason": reason, "detail": detail})


def make_source(source: str, state_event: str, *, failures: int = 0, detail: str = "", ts: float) -> dict[str, object]:
    """Record a change in source health or approval."""
    return _record("source", ts, {"source": source, "event": state_event, "failures": failures, "detail": detail})


def _strings(entry: Mapping[str, object], *keys: str) -> None:
    for key in keys:
        if not isinstance(entry.get(key), str):
            raise TypeError(f"{key} must be a string")


def _required_text(entry: Mapping[str, object], *keys: str) -> None:
    for key in keys:
        value = entry.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a nonempty string")


def _string_list(entry: Mapping[str, object], key: str) -> list[str]:
    value = entry.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{key} must be a list of strings")
    return value


def _number(value: object, key: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f"{key} must be a finite number")
    return value


def _integer(value: object, key: str, minimum: int) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{key} must be an integer of at least {minimum}")


def _flag(entry: Mapping[str, object], *keys: str) -> None:
    for key in keys:
        if not isinstance(entry.get(key), bool):
            raise TypeError(f"{key} must be a boolean")


def _listener(name: object) -> None:
    if not isinstance(name, str) or not is_valid(name):
        raise ValueError(f"invalid listener: {name!r}")


def _level(entry: Mapping[str, object]) -> None:
    if entry.get("level") not in LEVELS:
        raise ValueError("invalid signal level")


def _validate_event(entry: Mapping[str, object]) -> None:
    _required_text(entry, "id", "source", "kind", "classified_by")
    _strings(entry, "text", "action", "tag")
    _level(entry)
    within = entry.get("within", False)
    if within is not None and _number(within, "within") < 0:
        raise ValueError("within cannot be negative")
    facts = entry.get("facts")
    if not isinstance(facts, Mapping):
        raise TypeError("facts must be a mapping")
    check_facts(facts)
    _string_list(entry, "labels")
    _string_list(entry, "steps")
    if "unsure_at" not in entry or (entry["unsure_at"] is not None and not isinstance(entry["unsure_at"], str)):
        raise ValueError("unsure_at must be a string or None")
    _flag(entry, "drop_refused")
    if not 0 <= _number(entry.get("confidence"), "confidence") <= 1:
        raise ValueError("confidence must be between zero and one")
    if _number(entry.get("cost_ms"), "cost_ms") < 0:
        raise ValueError("cost_ms cannot be negative")


def _validate_delivery(entry: Mapping[str, object]) -> None:
    _level(entry)
    _number(entry.get("due"), "due")
    _flag(entry, "unsure", "dead_letter")
    _string_list(entry, "notes")
    role, to = entry.get("role"), entry.get("to")
    chain = _string_list(entry, "chain")
    if role == "owner":
        if not chain or chain[0] != to or len(set(chain)) != len(chain):
            raise ValueError("an owner delivery needs a chain starting with its recipient, without repeats")
        for name in chain:
            _listener(name)
    elif chain:
        raise ValueError("only owner deliveries carry a chain")
    _validate_endpoint(entry, role, to)


def _validate_endpoint(entry: Mapping[str, object], role: object, to: object) -> None:
    if role == "attention":
        if to != OWNER or entry.get("attention_kind") not in _ATTENTION_KINDS:
            raise ValueError("Attention requires the owner endpoint and a valid kind")
    else:
        _listener(to)
        if "attention_kind" in entry or role not in ("owner", "fyi", "briefing"):
            raise ValueError("invalid delivery role or Attention kind")
        if role == "briefing" and to != MANAGER:
            raise ValueError("briefing goes to the manager")


def _validate_resolve(entry: Mapping[str, object]) -> None:
    _listener(entry.get("by"))
    _strings(entry, "note")
    outcome = entry.get("outcome")
    if outcome not in _OUTCOMES:
        raise ValueError("invalid resolve outcome")
    if outcome != "delegated":
        _required_text(entry, "note")
    if outcome == "passed":
        to = entry.get("next_owner")
        if to != OWNER:
            _listener(to)
        if to == entry["by"]:
            raise ValueError("cannot pass to the current owner")
    elif "next_owner" in entry:
        raise ValueError("only a pass names the next owner")


def _validate_message(entry: Mapping[str, object]) -> None:
    _required_text(entry, "id", "from", "from_role", "kind")
    _strings(entry, "initiative", "title", "body", "file", "re")
    _listener(entry.get("to"))
    for name in _string_list(entry, "cc"):
        _listener(name)


def _validate_source(entry: Mapping[str, object]) -> None:
    _required_text(entry, "source")
    _strings(entry, "detail")
    _integer(entry.get("failures"), "failures", 0)
    if entry.get("event") not in ("up", "down", "unapproved"):
        raise ValueError("invalid source state event")


def _validate_drop(entry: Mapping[str, object]) -> None:
    _strings(entry, "path", "reason")
    _required_text(entry, "classified_by")


def _validate_dead(entry: Mapping[str, object]) -> None:
    _required_text(entry, "reason")
    _strings(entry, "detail")


def validate_entry(entry: Mapping[str, object]) -> None:
    """Reject invalid records before or after the log assigns their sequence."""
    kind = entry.get("type")
    if not isinstance(kind, str) or kind not in ENTRY_TYPES:
        raise ValueError("invalid log entry type")
    _number(entry.get("ts"), "ts")
    if "seq" in entry:
        _integer(entry["seq"], "seq", 1)
    if kind in ("delivery", "resolve", "drop", "dead"):
        _required_text(entry, "event_id")
    validators = {
        "event": _validate_event,
        "delivery": _validate_delivery,
        "resolve": _validate_resolve,
        "message": _validate_message,
        "drop": _validate_drop,
        "dead": _validate_dead,
        "source": _validate_source,
    }
    validators[kind](entry)
