"""Check a proposed tree and its routes against the owner's branch fixtures."""

from __future__ import annotations

import json
from collections.abc import Sequence, Set
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from bus import router, tree
from bus.event import Event, from_record
from bus.levels import BusSettings


@dataclass(frozen=True)
class FixtureCase:
    """Expected classification and initial recipients for one made-up event."""

    name: str
    event: Event
    lookups: dict[str, str]
    expect_leaf: str
    expect_to: tuple[str, ...]
    expect_path: str | None = None


@dataclass(frozen=True)
class FixtureResult:
    """The actual branch and any mismatches for one fixture."""

    name: str
    path: str
    problems: tuple[str, ...]


def _case(raw: object) -> FixtureCase:
    if not isinstance(raw, dict):
        raise TypeError("expected a fixture object")
    name, record, leaf, recipients = (raw.get(k) for k in ("name", "event", "expect_leaf", "expect_to"))
    if not isinstance(name, str) or not name.strip() or not isinstance(record, dict):
        raise ValueError("fixture needs a name and event object")
    if not isinstance(leaf, str) or leaf not in {"route", "keep", "raise", "drop", "unsure", "dead"}:
        raise ValueError(f"{name}: invalid expect_leaf")
    if not isinstance(recipients, list) or not all(isinstance(item, str) for item in recipients):
        raise ValueError(f"{name}: expect_to must list listener names")
    path, answers = raw.get("expect_path"), raw.get("lookups", {})
    if path is not None and not isinstance(path, str):
        raise ValueError(f"{name}: expect_path must be a path string")
    if not isinstance(answers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in answers.items()):
        raise ValueError(f"{name}: lookups must map program names to answers")
    event = from_record({"ts": 0, "id": f"{record.get('source', '')}:{name}", **record})
    if not event.source or not event.kind or not event.id:
        raise ValueError(f"{name}: event needs a source, kind and id")
    return FixtureCase(name, event, cast(dict[str, str], answers), leaf, tuple(recipients), path)


def _cases(path: Path) -> list[FixtureCase]:
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise TypeError("expected an array of fixtures")
    return [_case(raw) for raw in data]


def _load_file(path: Path) -> list[FixtureCase]:
    try:
        return _cases(path)
    except (OSError, TypeError, ValueError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def load(folder: Path) -> list[FixtureCase]:
    """Load the fixture arrays in filename order; invalid files name their path."""
    return [case for path in sorted(folder.glob("*.json")) for case in _load_file(path)]


def _evaluate(root: tree.Node | tree.Leaf, case: FixtureCase, known: Set[str], settings: BusSettings) -> FixtureResult:
    decision = tree.classify(case.event, root, lookups=lambda name, _ident, _facts: case.lookups.get(name))
    path = "/".join(decision.path)
    leaf = "dead" if decision.leaf is None else type(decision.leaf).__name__.lower()
    routed = router.route(case.event, decision, known, settings=settings)
    recipients = tuple(entry["to"] for entry in routed if entry["type"] == "delivery")
    checks = [("leaf", case.expect_leaf, leaf), ("to", case.expect_to, recipients)]
    if case.expect_path is not None:
        checks.append(("path", case.expect_path, path))
    problems = tuple(f"expected {key} {want!r}, got {actual!r}" for key, want, actual in checks if want != actual)
    return FixtureResult(case.name, path or "ROOT", problems)


def run(
    root: tree.Node | tree.Leaf, cases: Sequence[FixtureCase], *, known_listeners: Set[str], settings: BusSettings
) -> list[FixtureResult]:
    """Classify and route each fixture without subprocess lookups or writes."""
    return [_evaluate(root, case, known_listeners, settings) for case in cases]
