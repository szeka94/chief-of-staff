"""Normalize events and remember keyed ids only after the pipeline accepts them."""

from __future__ import annotations

import fcntl
import json
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from bus.event import Event, FactValue, check_facts, event_id, from_record, next_unkeyed, signal_metadata

_SOURCE = re.compile(r"(?:[a-zA-Z0-9_-]+\.)?[a-zA-Z0-9][a-zA-Z0-9_-]*")
_KIND = re.compile(r"[a-z][a-z0-9_]*")


class Seen:
    """A bounded window of accepted keyed ids per source."""

    def __init__(self, folder: Path, limit: int = 500) -> None:
        if limit < 1:
            raise ValueError("the seen window must keep at least one id")
        self.folder = folder
        self.limit = limit

    @contextmanager
    def accept(self, source: str, ident: str) -> Iterator[bool]:
        """Yield whether an id is new, committing it only after successful processing."""
        if not _SOURCE.fullmatch(source):
            raise ValueError(f"invalid source name: {source!r}")
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{source}.json"
        with (self.folder / f"{source}.lock").open("a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                data = {"ids": []}
            ids: list[str] = data["ids"]
            fresh = ident not in ids
            yield fresh
            if fresh:
                tmp = self.folder / f"{source}.tmp"
                tmp.write_text(json.dumps({"ids": [*ids, ident][-self.limit :]}) + "\n", encoding="utf-8")
                tmp.replace(path)


def _normalize(
    raw: Mapping[str, object], source: str, now: float, forced_facts: Mapping[str, FactValue] | None
) -> tuple[Event, bool]:
    kind, text = raw.get("kind"), raw.get("text")
    if not isinstance(kind, str) or not _KIND.fullmatch(kind) or not isinstance(text, str):
        raise ValueError("an event needs a snake_case kind and text")
    key, facts = signal_metadata({"key": raw.get("key"), "facts": raw.get("facts")})
    facts.update(forced_facts or {})
    ident = event_id(source, key, now, next_unkeyed() if key is None else 0)
    event = from_record({**raw, "source": source, "ts": now, "id": ident, "facts": facts})
    check_facts(event.facts)  # includes a possible legacy tag and any forced facts
    return event, key is not None


class Ingest:
    """Accept raw events, with an optional classify-and-log hook for new events."""

    def __init__(
        self, seen: Seen, clock: Callable[[], float], *, on_event: Callable[[Event], Event] | None = None
    ) -> None:
        self.seen = seen
        self.clock = clock
        self.on_event = on_event

    def _deliver(self, event: Event) -> Event:
        return event if self.on_event is None else self.on_event(event)

    def take(
        self, raw: Mapping[str, object], source: str, *, forced_facts: Mapping[str, FactValue] | None = None
    ) -> tuple[Event | None, bool]:
        """Return the accepted event, or (None, True) for a duplicate."""
        event, keyed = _normalize(raw, source, self.clock(), forced_facts)
        if not keyed:
            return self._deliver(event), False
        with self.seen.accept(source, event.id) as fresh:
            return (self._deliver(event), False) if fresh else (None, True)
