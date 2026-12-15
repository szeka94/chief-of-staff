"""Unclassified events, ids and small flat facts."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import count
from typing import Union

from bus.levels import IMPORTANT, wait_of

FactValue = Union[str, int, float, bool, None]
_MAX_FACTS = 32
_MAX_FACT_BYTES = 4096
_SEEN_LIMIT = 500
_unkeyed = count(1)


@dataclass(frozen=True)
class Event:
    """One normalized event before classification."""

    id: str
    source: str
    kind: str
    text: str
    ts: float
    action: str = ""
    tag: str = ""
    level: str = IMPORTANT
    within: float | None = None
    facts: dict[str, FactValue] = field(default_factory=dict)


def next_unkeyed() -> int:
    """Allocate the next unkeyed serial in this process."""
    return next(_unkeyed)


def _check_key(key: object) -> str | None:
    """Reject keys that are not strings or absent."""
    if key is not None and not isinstance(key, str):
        raise ValueError("key must be a string or None")
    return key


def event_id(source: str, key: str | None, ts: float, seq: int) -> str:
    """Format a keyed id or an unkeyed millisecond timestamp and serial."""
    _check_key(key)
    return f"{source}:{key}" if key is not None else f"{source}:{int(ts * 1000)}-{seq}"


def check_facts(facts: Mapping[str, object] | None) -> dict[str, FactValue]:
    """Copy a flat map of JSON scalars, at most 32 fields and 4 KiB of JSON."""
    if facts is None:
        return {}
    if not isinstance(facts, Mapping) or len(facts) > _MAX_FACTS:
        raise ValueError(f"facts must be a mapping of at most {_MAX_FACTS} fields")
    checked: dict[str, FactValue] = {}
    for key, value in facts.items():
        if not isinstance(key, str) or (value is not None and not isinstance(value, (str, int, float, bool))):
            raise ValueError("facts must have string keys and JSON scalar values")
        checked[key] = value
    if len(json.dumps(checked, allow_nan=False, separators=(",", ":"))) > _MAX_FACT_BYTES:
        raise ValueError(f"facts must fit in {_MAX_FACT_BYTES} bytes of JSON")
    return checked


def _record_facts(value: object) -> dict[str, FactValue]:
    if value is not None and not isinstance(value, Mapping):
        raise ValueError("facts must be a mapping")
    return check_facts(value)


def signal_metadata(options: Mapping[str, object]) -> tuple[str | None, dict[str, FactValue]]:
    """Validate the optional key and facts of a classic signal."""
    extra = options.keys() - {"key", "facts"}
    if extra:
        raise TypeError(f"unexpected signal option: {min(extra)!r}")
    return _check_key(options.get("key")), _record_facts(options.get("facts"))


def seen_before(seen: dict[str, list[str]], source: str, ident: str) -> bool:
    """Remember a keyed id in the source's bounded window, returning whether it was already there."""
    ids = seen.setdefault(source, [])
    if ident in ids:
        return True
    ids.append(ident)
    del ids[:-_SEEN_LIMIT]
    return False


def to_record(event: Event) -> dict[str, object]:
    """Copy the event fields into a JSON-ready record."""
    return {**vars(event), "facts": dict(event.facts)}


def _string(record: Mapping[str, object], name: str, default: str = "") -> str:
    value = record.get(name, default)
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    return value


def _number(value: object, name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise TypeError(f"{name} must be a number")
    return value


def from_record(record: Mapping[str, object]) -> Event:
    """Read a record, using a legacy tag as an initiative fact if none was supplied."""
    facts = _record_facts(record.get("facts"))
    tag = _string(record, "tag")
    if tag:
        facts.setdefault("initiative", tag)
    value = record.get("within")
    within = None if value is None else _number(value, "within")
    level = _string(record, "level", IMPORTANT)
    wait_of(level, within)
    return Event(
        id=_string(record, "id"),
        source=_string(record, "source"),
        kind=_string(record, "kind"),
        text=_string(record, "text"),
        ts=_number(record.get("ts"), "ts"),
        action=_string(record, "action"),
        tag=tag,
        level=level,
        within=within,
        facts=facts,
    )
