"""Stable bus addresses, separate from terminal names."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence, Set
from dataclasses import dataclass

MANAGER = "manager"
OWNER = "owner"
_SPECIALIST_PARTS = 2


@dataclass(frozen=True)
class ParsedListener:
    """The parts of a stable listener name."""

    kind: str
    initiative: str = ""
    name: str = ""
    session_id: str = ""


@dataclass(frozen=True)
class SessionIdentity:
    """The registered role and ownership of a session, not its terminal id."""

    role: str | None
    initiative: str = ""
    specialist_name: str = ""
    job: str = ""
    opened_by: str = ""
    own_home: bool = True


def _component(part: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", part):
        raise ValueError(f"invalid listener component: {part!r}")
    return part


def im(initiative: str) -> str:
    """Name an initiative manager's listener."""
    return f"im.{_component(initiative)}"


def specialist(initiative: str, name: str) -> str:
    """Name a standing specialist's listener."""
    return f"specialist.{_component(initiative)}.{_component(name)}"


def agent(session_id: str) -> str:
    """Name a durable message recipient by session id."""
    return f"agent.{_component(session_id)}"


def parse(name: str) -> ParsedListener:
    """Split a listener name, rejecting malformed names and the Attention endpoint."""
    kind, *parts = name.split(".")
    if kind == MANAGER and not parts:
        return ParsedListener(kind)
    if kind == "im" and len(parts) == 1:
        return ParsedListener(kind, initiative=_component(parts[0]))
    if kind == "specialist" and len(parts) == _SPECIALIST_PARTS:
        return ParsedListener(kind, initiative=_component(parts[0]), name=_component(parts[1]))
    if kind == "agent" and len(parts) == 1:
        return ParsedListener(kind, session_id=_component(parts[0]))
    raise ValueError(f"invalid listener name: {name!r}")


def is_valid(name: str) -> bool:
    """Check the spelling of a stable listener name."""
    try:
        parse(name)
    except ValueError:
        return False
    return True


def branch_owner(path: Sequence[str], known: Set[str]) -> tuple[str, ...]:
    """Return the branch IM, when registered, followed by the manager."""
    name = f"im.{path[0]}" if path else ""
    return (name, MANAGER) if name in known and is_valid(name) else (MANAGER,)


def specialist_problems(
    names: Sequence[str], branch: str, check: Callable[[str, str], str | None] | None
) -> Iterator[str]:
    """Check each specialist address through the install's branch validator."""
    for name in names:
        if name.startswith("specialist."):
            problem = check(name, branch) if check is not None else f"{name!r} has no standing registry validation"
            if problem is not None:
                yield problem


def _session_name(ident: SessionIdentity, *, standing: bool) -> str | None:
    if not ident.own_home or ident.opened_by or (ident.job and not standing):
        return None
    if ident.role == "specialist" or (ident.role == "agent" and ident.specialist_name):
        return specialist(ident.initiative, ident.specialist_name)
    if ident.role == MANAGER:
        return MANAGER
    if ident.role == "initiative-manager":
        return im(ident.initiative)
    return None


def session_listener(ident: SessionIdentity, known: Set[str] | None = None) -> str | None:
    """Map a session's address, allowing standing jobs only in a supplied listener set."""
    if known is not None and ident.role == "agent":
        return None
    try:
        name = _session_name(ident, standing=known is not None and ident.role == "specialist")
    except ValueError:
        return None
    return name if known is None or name in known else None
