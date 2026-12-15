"""Turn a classification into append-ready bus records without delivering it."""

from __future__ import annotations

from collections.abc import Callable, Set
from dataclasses import replace

from bus.entries import DeliverySpec, make_dead, make_delivery, make_drop
from bus.event import Event
from bus.levels import URGENT, BusSettings, wait_of
from bus.listeners import MANAGER, OWNER, branch_owner, is_valid, specialist_problems
from bus.tree import Decision, Drop, Keep, Raise, Route, Unsure


def _known(names: tuple[str, ...], listeners: Set[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name for name in names if name in listeners and is_valid(name)))


def _dead(spec: DeliverySpec, reason: str, detail: str, ts: float) -> list[dict[str, object]]:
    return [
        make_dead(spec.event_id, reason, detail, ts=ts),
        make_delivery(replace(spec, to=MANAGER, chain=(MANAGER,), dead_letter=True), ts),
    ]


def _route_leaf(
    spec: DeliverySpec,
    leaf: Route,
    listeners: Set[str],
    ts: float,
    *,
    branch: str,
    specialist_check: Callable[[str, str], str | None] | None,
) -> list[dict[str, object]]:
    invalid = next(specialist_problems((*leaf.owner_chain, *leaf.fyi), branch, specialist_check), None)
    if invalid is not None:
        return _dead(spec, "invalid_specialist_leaf", invalid, ts)
    chain = _known(leaf.owner_chain, listeners)
    if chain:
        records = [make_delivery(replace(spec, to=chain[0], chain=chain), ts)]
    else:
        records = _dead(spec, "no_recipient", "Route names no known owner", ts)
    current = chain[0] if chain else MANAGER
    records.extend(
        make_delivery(replace(spec, to=name, role="fyi"), ts) for name in _known(leaf.fyi, listeners) if name != current
    )
    return records


def _initial_delivery(event: Event, leaf: object, ts: float, settings: BusSettings) -> DeliverySpec:
    level, within = event.level, event.within
    if isinstance(leaf, Route):
        if leaf.level is not None:
            level = leaf.level
        if leaf.within is not None:
            within = leaf.within
    return DeliverySpec(event.id, MANAGER, "owner", level, ts + wait_of(level, within, settings))


def route(
    event: Event,
    decision: Decision,
    known_listeners: Set[str],
    *,
    settings: BusSettings,
    now: float | None = None,
    specialist_check: Callable[[str, str], str | None] | None = None,
) -> list[dict[str, object]]:
    """Route through registered listeners, refusing invalid specialist leaves."""
    ts = event.ts if now is None else now
    leaf = decision.leaf
    spec = _initial_delivery(event, leaf, ts, settings)
    if isinstance(leaf, Route):
        branch = decision.path[0] if decision.path else ""
        return _route_leaf(spec, leaf, known_listeners, ts, branch=branch, specialist_check=specialist_check)
    if leaf is None:
        node = decision.steps[-1] if decision.steps else "ROOT"
        return _dead(spec, "no_branch", f"Pick {node!r} matched no branch", ts)
    if isinstance(leaf, Keep):
        return [make_delivery(replace(spec, role="briefing"), ts)]
    if isinstance(leaf, Raise):
        return [make_delivery(replace(spec, to=OWNER, role="attention", attention_kind=leaf.kind, due=ts), ts)]
    if isinstance(leaf, Drop) and event.level != URGENT:
        return [make_drop(event.id, "/".join(decision.path), leaf.reason, decision.classified_by, ts=ts)]
    chain = branch_owner(decision.path, known_listeners)
    return [make_delivery(replace(spec, to=chain[0], chain=chain, unsure=isinstance(leaf, Unsure)), ts)]
