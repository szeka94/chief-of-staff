"""Compare two trees over fact-carrying history without delivering events."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from bus.event import from_record
from bus.tree import Decision, Drop, Leaf, LookupAsk, Node, Unsure, classify


@dataclass(frozen=True)
class EventDiff:
    """The old and new outcomes for one event id."""

    event_id: str
    old_path: str
    new_path: str
    old_leaf: str
    new_leaf: str


@dataclass(frozen=True)
class ReplayDiff:
    """Disjoint changes, unchanged events and events without recorded facts."""

    moved: list[EventDiff] = field(default_factory=list)
    newly_dropped: list[EventDiff] = field(default_factory=list)
    newly_unsure: list[EventDiff] = field(default_factory=list)
    same: int = 0
    skipped: int = 0


def classic_entries(path: Path) -> Iterator[dict[str, object]]:
    """Read complete classic journal lines as event entries without adding facts."""
    with suppress(FileNotFoundError), path.open("rb") as stream:
        for line in stream:
            if line.endswith(b"\n"):
                row: object = json.loads(line)
                if isinstance(row, dict):
                    yield {**cast(dict[str, object], row), "type": "event"}


def _leaf(decision: Decision) -> str:
    return "dead" if decision.leaf is None else repr(decision.leaf)


def _change(ident: str, before: Decision, after: Decision, diff: ReplayDiff) -> bool:
    if (before.path, before.leaf) == (after.path, after.leaf):
        return False
    change = EventDiff(ident, "/".join(before.path), "/".join(after.path), _leaf(before), _leaf(after))
    if isinstance(after.leaf, Drop) and not isinstance(before.leaf, Drop):
        diff.newly_dropped.append(change)
    elif isinstance(after.leaf, Unsure) and not isinstance(before.leaf, Unsure):
        diff.newly_unsure.append(change)
    else:
        diff.moved.append(change)
    return True


def replay(
    entries: Iterable[Mapping[str, object]],
    old_root: Node | Leaf,
    new_root: Node | Leaf,
    *,
    lookups: LookupAsk | None = None,
) -> ReplayDiff:
    """Evaluate both trees against the same events, reporting only outcome changes."""
    diff = ReplayDiff()
    same = skipped = 0
    for record in entries:
        if record.get("type") != "event":
            continue
        if not isinstance(record.get("facts"), Mapping):
            skipped += 1
            continue
        event = from_record(record)
        before = classify(event, old_root, lookups=lookups)
        after = classify(event, new_root, lookups=lookups)
        same += not _change(event.id, before, after, diff)
    return ReplayDiff(diff.moved, diff.newly_dropped, diff.newly_unsure, same, skipped)
