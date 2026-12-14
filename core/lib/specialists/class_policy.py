"""Build specialist rule sources from an approved class and its home's narrowing."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from importlib import import_module
from pathlib import Path
from typing import cast

from . import interface, manifest, mcp_access, registry, store
from .manifest import ClassPolicy, McpSlot

_Rules = tuple[str, ...]


@dataclass(frozen=True)
class Narrowing:
    """The only changes an instance can make to its class policy."""

    deny: _Rules = ()
    ask: _Rules = ()
    only: _Rules = ()


@dataclass(frozen=True)
class Effective:
    """Class rules bound to concrete servers, with the interface's restrictions."""

    deny: _Rules
    ask: _Rules
    allow: _Rules
    only: _Rules
    may_grant: _Rules
    servers: tuple[str, ...]

    def only_for(self, tool: str) -> _Rules:
        """Select the filter for this tool kind; all MCP tools count as one kind."""
        kind = _kind(tool)
        return tuple(rule for rule in self.only if _kind(rule) == kind)

    def covers_grant(self, rule: str) -> bool:
        """Allow a grant only when one class ceiling provably covers the whole rule."""
        target = _rule(rule)
        return any(_covers(_rule(ceiling), target, self.servers) for ceiling in self.may_grant)


def _rule(rule: str) -> tuple[str, str | None]:
    return cast("tuple[str, str | None]", vars(import_module("policy"))["_rule"](rule))


def _kind(tool: str) -> str:
    return "MCP" if tool.startswith("mcp__") else tool.partition("(")[0]


def narrowing(raw: Mapping[str, object]) -> Narrowing:
    """Validate deny, ask and only; any other interface policy field is refused."""
    if extra := raw.keys() - {"deny", "ask", "only"}:
        raise ValueError(f"narrow: unknown field {min(extra)}")
    return Narrowing(**{key: _rules(value, key) for key, value in raw.items()})


def _rules(values: object, key: str) -> _Rules:
    if not isinstance(values, (list, tuple)) or not all(isinstance(rule, str) for rule in values):
        raise ValueError(f"narrow.{key}: expected a list of rules")
    rules = tuple(values)
    for rule in rules:
        _rule(rule)
    return rules


def effective(
    rules: ClassPolicy, narrow: Narrowing, *, slots: Mapping[str, McpSlot], bindings: Mapping[str, str]
) -> Effective:
    """Rewrite class slot rules and add restrictions, never any instance allow."""
    for rule in (*narrow.deny, *narrow.ask, *narrow.only):
        _rule(rule)
    bound = mcp_access.bind(slots, bindings)

    def rewrite(items: _Rules, *, positive: bool = False) -> _Rules:
        return tuple(concrete for rule in items for concrete in _rewrite(rule, tuple(slots), bound, positive=positive))

    return Effective(
        narrow.deny + rewrite(rules.deny),
        narrow.ask + rewrite(rules.ask),
        rewrite(rules.allow, positive=True),
        narrow.only,
        rewrite(rules.may_grant, positive=True),
        tuple(access.server for access in bound.values()),
    )


def _rewrite(rule: str, slots: tuple[str, ...], bound: Mapping[str, mcp_access.Access], *, positive: bool) -> _Rules:
    name, _ = _rule(rule)
    if name.startswith("mcp__"):
        return mcp_access.rewrite(rule, slots, bound, positive=positive)
    return (rule,)


def _covers(outer: tuple[str, str | None], inner: tuple[str, str | None], servers: tuple[str, ...]) -> bool:
    name, pattern = outer
    target, detail = inner
    if name.startswith("mcp__") and target.startswith("mcp__"):
        server, method = mcp_access.rule_patterns(name, servers)
        dest, operation = mcp_access.rule_patterns(target, servers)
        return server == dest and server in servers and _mcp_covers(method, operation)
    if name != target or name.startswith("mcp__"):
        return False
    if pattern is None or pattern == detail:
        return True
    if name != "Bash" or detail is None or "*" in detail:
        return False
    matches = cast(Callable[[str, str], bool], import_module("attention").bash_matches)
    return matches(pattern, detail)


def _mcp_covers(pattern: str, operation: str) -> bool:
    return pattern in (operation, "*") or ("*" not in operation and fnmatchcase(operation, pattern))


def load(home: Path, name: str, specialist_home: str, *, user_home: Path) -> Effective:
    """Load the policy for a launch identity, refusing stale or incomplete onboarding."""
    ref = store.HomeRef.parse(specialist_home)
    folder = store.class_dir(home, name)
    loaded = manifest.load(folder)
    specialist = loaded.specialist
    if specialist is None:
        raise ValueError("; ".join(loaded.problems))
    if specialist.rules is None:
        raise ValueError("a specialist policy needs a session class")
    snapshot = interface.load(home, ref, specialist, user_home=user_home)
    available = registry.availability(home, ref, name, user_home=user_home)
    if not available.ok:
        raise ValueError(available.reason)
    if manifest.load(folder) != loaded or interface.load(home, ref, specialist, user_home=user_home) != snapshot:
        raise ValueError("class or interface changed while loading its policy")
    return effective(
        specialist.rules,
        narrowing(dict(snapshot.narrow)),
        slots=dict(specialist.mcp),
        bindings=dict(snapshot.bindings),
    )
