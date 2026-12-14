"""Count initiative tags without changing classic watch records."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping
from datetime import timedelta
from pathlib import Path


def tag_counts(records: Iterable[Mapping[str, object]]) -> dict[str, int]:
    """Count nonempty tag names, ignoring records with no usable tag."""
    tags = (record.get("tag") for record in records)
    return dict(Counter(tag for tag in tags if isinstance(tag, str) and tag))


def unknown_tags(records: Iterable[Mapping[str, object]], known: Collection[str]) -> dict[str, int]:
    """Count tag names that don't name a known initiative."""
    return {tag: count for tag, count in tag_counts(records).items() if tag not in known}


def _recent(lines: Iterable[str], now: float) -> Iterator[Mapping[str, object]]:
    cutoff = now - timedelta(days=30).total_seconds()
    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue  # a live watch may not have finished the last line
        if isinstance(record, dict):
            ts = record.get("ts")
            if isinstance(ts, (int, float)) and not isinstance(ts, bool) and cutoff <= ts <= now:
                yield record


def report(path: Path, known: Collection[str], now: float) -> list[str]:
    """Format the last 30 days of tag counts from a classic log, read-only."""
    try:
        with path.open(encoding="utf-8") as log:
            counts = tag_counts(_recent(log, now))
    except FileNotFoundError:
        return []
    return [f"{tag}: {count}" + (" (unknown)" if tag not in known else "") for tag, count in sorted(counts.items())]
