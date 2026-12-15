"""Shared rule precedence for parsed tool calls, independent of their rule source."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import NamedTuple, Protocol, TypeVar

ASK_OWNER = "needs the owner each time"
_Part = TypeVar("_Part")


class ClassRules(Protocol):
    """The class and its restrictions after binding the instance's servers."""

    @property
    def deny(self) -> tuple[str, ...]:
        """Rules that refuse a call outright."""

    @property
    def ask(self) -> tuple[str, ...]:
        """Rules that require approval for each call."""

    @property
    def allow(self) -> tuple[str, ...]:
        """Class allowances, independent of instance narrowing."""

    @property
    def servers(self) -> tuple[str, ...]:
        """Server names bound to the class slots."""

    def only_for(self, tool: str) -> tuple[str, ...]:
        """Return the instance filter for this tool kind."""

    def covers_grant(self, rule: str) -> bool:
        """Check the whole rule against the class's grant ceiling."""


class Decision(NamedTuple):
    """The outcome and its explanation, before a denial ID is assigned."""

    outcome: str
    rule: str
    reason: str


class Rules(NamedTuple):
    """Rules and lazy grant lookups for one call."""

    deny: Sequence[str]
    ask: Sequence[str]
    allowances: Callable[[], tuple[Sequence[str], Sequence[str]]]
    once: Callable[[], str] = str
    only: Sequence[str] = ()
    label: str = ""


def decide(
    rules: Rules,
    parts: Sequence[_Part],
    match: Callable[[str, _Part, str], bool],
    signed: Callable[[], bool],
) -> Decision:
    """Decide a nonempty call, requiring coverage of each part after deny and ask."""
    for kind, barriers in (("deny", rules.deny), ("ask", rules.ask)):
        if kind == "ask" and signed():
            return Decision("allow", "owner", "one-call grant from the owner")
        for rule in barriers:
            if any(match(rule, part, kind) for part in parts):
                return Decision("deny", rule, "denied by policy" if kind == "deny" else ASK_OWNER)
    allow, default = rules.allowances()
    matched = [_cover(part, allow, default, match) for part in parts]
    if all(matched):
        if rules.only and not all(any(match(rule, part, "allow") for rule in rules.only) for part in parts):
            return Decision("deny", "narrowed", f"outside what {rules.label} allows this specialist")
        return Decision("allow", matched[0], "allowed by policy")
    if rule := rules.once():
        return Decision("allow", rule, "one-call grant")
    return Decision("deny", "", "no rule allows this call")


def _cover(part: _Part, allow: Sequence[str], default: Sequence[str], match: Callable[[str, _Part, str], bool]) -> str:
    return next((r for r in allow if match(r, part, "allow")), "") or next(
        (r for r in default if match(r, part, "default")), ""
    )
