"""Summarize recorded classifications, routing and source health for a local day."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from bus.entries import DeliverySpec, make_delivery, make_event
from bus.event import Event
from bus.levels import INFO
from bus.listeners import MANAGER


def _strings(value: object) -> tuple[str, ...]:
    return tuple(item for item in value if isinstance(item, str)) if isinstance(value, (tuple, list)) else ()


def node_stats(entries: Iterable[Mapping[str, object]]) -> dict[str, dict[str, float | int]]:
    """Summarize visits, unsure outcomes and final model confidence by recorded node name."""
    rows = list(entries)
    drops = {row.get("event_id") for row in rows if row.get("type") == "drop"}
    visits: dict[str, Counter[str]] = defaultdict(Counter)
    confidence: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        steps = _strings(row.get("steps")) if row.get("type") == "event" else ()
        for node in steps:
            visits[node]["visits"] += 1
        if steps:
            stats = visits[steps[-1]]
            stats["drops"] += row.get("id") in drops
            stats["unsure"] += row.get("unsure_at") == steps[-1]
            if row.get("classified_by") == f"model:{steps[-1]}" and isinstance(
                score := row.get("confidence"), (int, float)
            ):
                confidence[steps[-1]].append(score)
    result: dict[str, dict[str, float | int]] = {}
    for node, stats in sorted(visits.items()):
        result[node] = {
            "visits": stats["visits"],
            "drops": stats["drops"],
            "unsure": stats["unsure"],
            "unsure_rate": stats["unsure"] / stats["visits"],
        }
        if scores := confidence.get(node):
            result[node]["mean_confidence"] = sum(scores) / len(scores)
    return result


def _event_paths(entries: Iterable[Mapping[str, object]]) -> dict[object, str]:
    paths = {}
    for row in entries:
        if row.get("type") == "event":
            labels = row.get("labels")
            paths[row.get("id")] = str(labels[0]) if isinstance(labels, (list, tuple)) and labels else "ROOT"
    return paths


def leaf_pass_rates(entries: Iterable[Mapping[str, object]]) -> dict[str, dict[str, float | int]]:
    """For each recorded leaf path, count owned events and those passed at least once."""
    records = list(entries)
    paths = _event_paths(records)
    owned: dict[str, set[object]] = defaultdict(set)
    passed = {row.get("event_id") for row in records if row.get("type") == "resolve" and row.get("outcome") == "passed"}
    for row in records:
        ident = row.get("event_id")
        if row.get("type") == "delivery" and row.get("role") == "owner" and ident in paths:
            owned[paths[ident]].add(ident)
    return {
        path: {"owned": len(ids), "passed": len(ids & passed), "pass_rate": len(ids & passed) / len(ids)}
        for path, ids in sorted(owned.items())
    }


def _source_status(state: Mapping[str, object], notice: Mapping[str, object], now: float) -> str:
    status = notice.get("event")
    at, last = notice.get("ts"), state.get("last_run")
    if status in ("down", "unapproved") and not (
        isinstance(at, (float, int)) and isinstance(last, (float, int)) and at < last <= now
    ):
        return str(status)
    if state.get("down") is True:
        return "down"
    due = state.get("next_run")
    return "silent" if isinstance(due, (int, float)) and due < now else "ok"


def source_health(
    states: Mapping[str, Mapping[str, object]], entries: Iterable[Mapping[str, object]], *, now: float
) -> dict[str, dict[str, object]]:
    """Report last logged events and current poll health without exposing bookmarks."""
    notices: dict[str, Mapping[str, object]] = {}
    latest: dict[str, float] = {}
    for row in entries:
        name, ts = row.get("source"), row.get("ts")
        if not isinstance(name, str):
            continue
        if row.get("type") == "source":
            notices[name] = row
        if row.get("type") == "event" and isinstance(ts, (int, float)) and ts <= now:
            latest[name] = max(ts, latest.get(name, ts))
    health: dict[str, dict[str, object]] = {}
    for name in sorted(states.keys() | notices.keys()):
        state, notice = states.get(name, {}), notices.get(name, {})
        health[name] = {
            "status": _source_status(state, notice, now),
            "last_event": latest.get(name),
            "failures": state.get("failures", notice.get("failures", 0)),
            "last_run": state.get("last_run"),
            "next_run": state.get("next_run"),
        }
    return health


def local_day(ts: float, tz: ZoneInfo) -> date:
    """Find the calendar day in the owner's time zone."""
    return datetime.fromtimestamp(ts, tz).date()


def _day_entries(entries: Iterable[Mapping[str, object]], day: date, tz: ZoneInfo) -> Iterable[Mapping[str, object]]:
    return (row for row in entries if isinstance(ts := row.get("ts"), (int, float)) and local_day(ts, tz) == day)


def daily(
    entries: Sequence[Mapping[str, object]],
    states: Mapping[str, Mapping[str, object]],
    *,
    day: str,
    tz: ZoneInfo,
    duplicates: int = 0,
) -> str:
    """Render the local day's drops, dead letters, unsure and pass rates, and source health."""
    selected = date.fromisoformat(day)
    rows = [row for row in _day_entries(entries, selected, tz) if row.get("kind") != "bus_daily_digest"]
    events = [row for row in rows if row.get("type") == "event"]
    unsure = sum(isinstance(row.get("unsure_at"), str) for row in events)
    drops = Counter(str(row.get("path") or "ROOT") for row in rows if row.get("type") == "drop")
    dead = Counter(str(row.get("reason")) for row in rows if row.get("type") == "dead")
    end = datetime.combine(selected + timedelta(days=1), datetime.min.time(), tz).timestamp()
    past = (row for row in entries if isinstance(ts := row.get("ts"), (int, float)) and ts < end)
    health = source_health(states, past, now=end)
    lines = [f"Bus digest {day}", f"Events: {len(events)}; unsure: {unsure} ({unsure / max(len(events), 1):.0%})"]
    lines.append(f"Duplicates: {duplicates}")
    cost = sum(ms for row in events if isinstance(ms := row.get("cost_ms"), (int, float)))
    if events:
        lines.append(f"Mean classification time: {cost / len(events):.1f} ms")
    lines.append(f"Drops: {sum(drops.values())}")
    lines.extend(f"  {path}: {count}" for path, count in sorted(drops.items()))
    lines.append(f"Dead letters: {sum(dead.values())}")
    lines.extend(f"  {reason}: {count}" for reason, count in sorted(dead.items()))
    lines.extend(_node_line(name, row) for name, row in node_stats(rows).items())
    lines.extend(
        f"  {path}: {row['pass_rate']:.0%} passed over {row['owned']} owned"
        for path, row in leaf_pass_rates(rows).items()
    )
    lines.extend(_source_line(name, row, tz) for name, row in health.items())
    return "\n".join(lines)


def _node_line(name: str, row: Mapping[str, float | int]) -> str:
    summary = f"{name}: {row['unsure_rate']:.0%} unsure over {row['visits']} visits; {row['drops']} drops"
    if "mean_confidence" in row:
        summary += f"; mean confidence {row['mean_confidence']:.0%}"
    return f"  {summary}"


def _source_line(name: str, row: Mapping[str, object], tz: ZoneInfo) -> str:
    ts = row.get("last_event")
    latest = datetime.fromtimestamp(ts, tz).isoformat(timespec="seconds") if isinstance(ts, (int, float)) else "none"
    return f"  Source {name}: {row['status']}; failures: {row['failures']}; last event: {latest}"


def saved_daily(entries: Iterable[Mapping[str, object]], day: str) -> str | None:
    """Find the report as sent, including counters that are not separate log entries."""
    ident = f"bus:daily-digest:{day}"
    return next(
        (
            text
            for row in entries
            if row.get("id") == ident
            and row.get("kind") == "bus_daily_digest"
            and isinstance(text := row.get("text"), str)
        ),
        None,
    )


def daily_event(
    entries: Sequence[Mapping[str, object]],
    states: Mapping[str, Mapping[str, object]],
    *,
    day: str,
    now: float,
    tz: ZoneInfo,
    duplicates: int = 0,
) -> list[dict[str, object]]:
    """Build a digest and a manager FYI, repairing a missing delivery after an interruption."""
    ident = f"bus:daily-digest:{day}"
    if any(row.get("type") == "delivery" and row.get("event_id") == ident for row in entries):
        return []
    records = []
    if saved_daily(entries, day) is None:
        text = daily(entries, states, day=day, tz=tz, duplicates=duplicates)
        records.append(make_event(Event(ident, "bus", "bus_daily_digest", text, now, level=INFO)))
    records.append(make_delivery(DeliverySpec(ident, MANAGER, "fyi", INFO, now), now))
    return records
