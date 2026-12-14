"""Classify events through an install's decision tree without exposing their text."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from dataclasses import dataclass
from math import isfinite
from types import MappingProxyType
from typing import Union

from bus.event import Event, FactValue
from bus.levels import URGENT


@dataclass(frozen=True)
class RuleInput:
    """The only fields a rule or pick can inspect."""

    source: str
    kind: str
    level: str
    facts: Mapping[str, FactValue]


@dataclass(frozen=True)
class Unsure:
    """Stop at the current branch and let its owner look at the event."""


UNSURE = Unsure()


@dataclass(frozen=True)
class Rule:
    """Add the rule name to the path on a match; otherwise take the no edge."""

    name: str
    test: Callable[[RuleInput], bool]
    yes: Node | Leaf | Unsure
    no: Node | Leaf | Unsure = UNSURE


@dataclass(frozen=True)
class Pick:
    """Add the chosen key to the path, or take the unsure edge for an unknown key."""

    name: str
    choose: Callable[[RuleInput], str]
    branches: Mapping[str, Node | Leaf | Unsure]
    unsure: Node | Leaf | Unsure | None = UNSURE


@dataclass(frozen=True)
class Lookup:
    """Choose a destination in this branch using an approved fact-only program."""

    name: str
    program: str
    branches: Mapping[str, Node | Leaf | Unsure]
    unsure: Node | Leaf | Unsure | None = UNSURE


@dataclass(frozen=True)
class ModelAnswer:
    """An owner-supplied model's branch choice and confidence in [0, 1]."""

    choice: str
    confidence: float


@dataclass(frozen=True)
class Model:
    """Choose a branch only if the owner's model meets the confidence threshold."""

    name: str
    ask: Callable[[Event], ModelAnswer]
    threshold: float
    branches: Mapping[str, Node | Leaf | Unsure]
    unsure: Node | Leaf | Unsure | None = UNSURE


@dataclass(frozen=True)
class Route:
    """Give the event to an owner chain and optionally copy FYI listeners."""

    owner_chain: tuple[str, ...]
    fyi: tuple[str, ...] = ()
    level: str | None = None
    within: float | None = None
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class Keep:
    """Hold the event for the manager's briefing."""


@dataclass(frozen=True)
class Raise:
    """Ask for an Attention item of the given kind."""

    kind: str


@dataclass(frozen=True)
class Drop:
    """Record why a non-urgent event needs no action."""

    reason: str


Node = Union[Rule, Pick, Lookup, Model]
Leaf = Union[Route, Keep, Raise, Drop]
Tree = Union[Node, Leaf, Unsure]
LookupAsk = Callable[[str, str, Mapping[str, FactValue]], Union[str, None]]


@dataclass(frozen=True)
class Decision:
    """Trace of one evaluation; None means no branch, not an unsure decision."""

    path: tuple[str, ...]
    leaf: Leaf | Unsure | None
    labels: tuple[str, ...]
    classified_by: str
    confidence: float = 1.0
    steps: tuple[str, ...] = ()
    unsure_at: str | None = None
    drop_refused: bool = False
    cost_ms: float = 0


def _model_choice(node: Model, event: Event) -> tuple[str | None, float]:
    answer = node.ask(event)
    if not isinstance(answer, ModelAnswer) or not isinstance(answer.choice, str):
        return None, 0
    score = answer.confidence
    if isinstance(score, bool) or not isfinite(score) or not 0 <= score <= 1:
        return None, 0
    return (answer.choice if score >= node.threshold else None), score


def _choose(
    node: Node, event: Event, data: RuleInput, lookups: LookupAsk | None
) -> tuple[Tree | None, str | None, float]:
    with suppress(Exception):  # An install's callback may fail on any event.
        if isinstance(node, Rule):
            return (node.yes, node.name, 1) if node.test(data) else (node.no, None, 1)
        confidence = 1.0
        if isinstance(node, Model):
            key, confidence = _model_choice(node, event)
        elif isinstance(node, Lookup):
            key = lookups(node.program, event.id, data.facts) if lookups is not None else None
        else:
            key = node.choose(data)
        if key is None:
            return (node.unsure if isinstance(node, Pick) else UNSURE), None, confidence
        if key in node.branches:
            return node.branches[key], None if isinstance(node, Lookup) else key, confidence
        return node.unsure, None, confidence
    return UNSURE, None, 0 if isinstance(node, Model) else 1


def _labels(path: tuple[str, ...], leaf: Leaf | Unsure | None) -> tuple[str, ...]:
    if isinstance(leaf, Unsure) and not path:
        return ("unclassified",)
    labels = ("/".join(path),) if path else ()
    if isinstance(leaf, Route):
        return (*labels, *leaf.labels)
    return labels


def classify(
    event: Event, root: Tree, *, lookups: LookupAsk | None = None, clock: Callable[[], float] | None = None
) -> Decision:
    """Evaluate an already checked tree; leave delivery to the router."""
    start = clock() if clock else 0
    data = RuleInput(event.source, event.kind, event.level, MappingProxyType(event.facts))
    current: Tree | None = root
    segments: list[str] = []
    steps: list[str] = []
    classified_by = "rule:ROOT"
    confidence = 1.0
    while isinstance(current, (Rule, Pick, Lookup, Model)):
        steps.append(current.name)
        kind = type(current).__name__.lower() if isinstance(current, (Lookup, Model)) else "rule"
        classified_by = f"{kind}:{current.name}"
        current, segment, score = _choose(current, event, data, lookups)
        confidence = min(confidence, score)
        if segment is not None:
            segments.append(segment)
    path = tuple(segments)
    node = steps[-1] if steps else "ROOT"
    unsure_at = node if isinstance(current, Unsure) else None
    drop_refused = isinstance(current, Drop) and event.level == URGENT
    if drop_refused:
        owners = (f"im.{path[0]}", "manager") if path else ("manager",)
        current = Route(owners, level=URGENT)
    return Decision(
        path,
        current,
        _labels(path, current),
        classified_by,
        confidence=confidence,
        steps=tuple(steps),
        unsure_at=unsure_at,
        drop_refused=drop_refused,
        cost_ms=(clock() - start) * 1000 if clock else 0,
    )


def edges(tree: Tree) -> Iterator[tuple[str, str | None, Tree | None]]:
    """Yield each outgoing edge with its caption, path segment and destination."""
    if isinstance(tree, Rule):
        yield "yes", tree.name, tree.yes
        yield "no", None, tree.no
    elif isinstance(tree, (Pick, Lookup, Model)):
        for key, child in tree.branches.items():
            yield key, None if isinstance(tree, Lookup) else key, child
        yield "unsure", None, tree.unsure


def walk(root: Tree) -> Iterator[tuple[tuple[str, ...], Tree]]:
    """Visit each branch in order, retaining distinct paths to shared subtrees."""
    pending: list[tuple[tuple[str, ...], Tree, frozenset[int]]] = [((), root, frozenset())]
    while pending:
        path, node, ancestors = pending.pop()
        if id(node) in ancestors:
            raise ValueError(f"cycle in tree at {'/'.join(path) or 'ROOT'}")
        yield path, node
        for _, segment, child in reversed(tuple(edges(node))):
            if child is not None:
                child_path = path if segment is None else (*path, segment)
                pending.append((child_path, child, ancestors | {id(node)}))


def find_leaf(root: Tree, label: str) -> tuple[tuple[str, ...], Leaf] | None:
    """Find a leaf by its slash-separated path, not by any extra Route label."""
    for path, node in walk(root):
        if isinstance(node, (Route, Keep, Raise, Drop)) and "/".join(path) == label:
            return path, node
    return None
