"""Replay the current owner of an event and build claim-or-pass transitions."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, replace
from typing import cast
from zoneinfo import ZoneInfo

from bus.entries import DeliverySpec, ResolveSpec, make_delivery, make_resolve, validate_entry
from bus.levels import URGENT, BusSettings, pass_after
from bus.listeners import OWNER


@dataclass(frozen=True)
class OpenClaim:
    """Current owner, timer origin and remaining chain from the log."""

    owner: str
    since: float
    chain: tuple[str, ...]
    level: str
    notes: tuple[str, ...] = ()
    unsure: bool = False
    dead_letter: bool = False


@dataclass(frozen=True)
class ResolveAction:
    """An owner's requested outcome and its timestamp."""

    by: str
    outcome: str
    note: str
    ts: float


def _claim(entry: Mapping[str, object]) -> OpenClaim:
    return OpenClaim(
        owner=cast(str, entry["to"]),
        since=cast(float, entry["ts"]),
        chain=tuple(cast(list[str], entry["chain"])),
        level=cast(str, entry["level"]),
        notes=tuple(cast(list[str], entry["notes"])),
        unsure=cast(bool, entry["unsure"]),
        dead_letter=cast(bool, entry["dead_letter"]),
    )


def _apply_resolution(claims: dict[str, OpenClaim], ident: str, entry: Mapping[str, object]) -> None:
    claim = claims.get(ident)
    if claim is None or claim.owner != entry["by"]:
        return
    if entry["outcome"] == "delegated":
        claims[ident] = replace(claim, since=cast(float, entry["ts"]))
    else:
        del claims[ident]


def state(entries: Iterable[Mapping[str, object]]) -> dict[str, OpenClaim]:
    """Replay entries in log order; only an owner delivery opens a claim."""
    claims: dict[str, OpenClaim] = {}
    for entry in entries:
        kind = entry.get("type")
        if kind == "delivery" and entry.get("role") == "owner":
            validate_entry(entry)
            claims[cast(str, entry["event_id"])] = _claim(entry)
        elif kind == "resolve":
            validate_entry(entry)
            _apply_resolution(claims, cast(str, entry["event_id"]), entry)
    return claims


def _pass(event_id: str, claim: OpenClaim, note: str, ts: float) -> list[dict[str, object]]:
    chain = claim.chain[1:]
    to = chain[0] if chain else OWNER
    delivery = DeliverySpec(
        event_id=event_id,
        to=to,
        role="owner" if chain else "attention",
        level=claim.level,
        due=ts,
        chain=chain,
        notes=(*claim.notes, f"{claim.owner}: {note}"),
        unsure=claim.unsure,
        dead_letter=claim.dead_letter,
    )
    return [
        make_resolve(ResolveSpec(event_id, claim.owner, "passed", note, to), ts),
        make_delivery(delivery, ts),
    ]


def resolve(
    open_claims: Mapping[str, OpenClaim], event_id: str, action: ResolveAction, *, settings: BusSettings
) -> list[dict[str, object]]:
    """Return an owner's resolution or raise ValueError; settings affect only auto-pass."""
    del settings
    claim = open_claims.get(event_id)
    if claim is None:
        raise ValueError(f"event is not open: {event_id}")
    if action.by != claim.owner:
        raise ValueError(f"{action.by} does not own {event_id}")
    note = " ".join(action.note.split())
    if action.outcome == "passed":
        return _pass(event_id, claim, note, action.ts)
    if action.outcome == "delegated" and not note:
        note = "delegated"
    return [make_resolve(ResolveSpec(event_id, action.by, action.outcome, note), action.ts)]


def expire(
    open_claims: Mapping[str, OpenClaim], *, now: float, up: Set[str], tz: ZoneInfo, settings: BusSettings
) -> list[dict[str, object]]:
    """Pass each overdue claim one step, or pass an urgent claim whose owner is down."""
    records: list[dict[str, object]] = []
    for event_id, claim in open_claims.items():
        if claim.level == URGENT and claim.owner not in up:
            note = "auto-pass: owner is down"
        elif now >= pass_after(claim.level, claim.since, tz, settings):
            note = "auto-pass: wait expired"
        else:
            continue
        records.extend(_pass(event_id, claim, note, now))
    return records
