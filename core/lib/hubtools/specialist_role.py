"""Carry a specialist's launch identity and restrict whom it can contact."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import NamedTuple, Protocol

ROLE = "specialist"
LABELS = ("cos.specialist", "cos.home", "cos.job")


class Peer(Protocol):
    """The fields the message rule needs from a hub agent."""

    id: str
    role: str
    initiative: str
    opened_by: str


class Identity(NamedTuple):
    """The class, target home, and job supplied to the hub at launch."""

    name: str
    home: str
    job: str

    def env(self) -> dict[str, str]:
        """Pass identity explicitly in the hub MCP config and harness settings."""
        return dict(zip(("COS_SPECIALIST", "COS_SPECIALIST_HOME", "COS_JOB"), self))

    def labels(self) -> dict[str, str]:
        """Expose the identity in Herdr's registry."""
        return dict(zip(LABELS, self))


def identity(env: Mapping[str, str], initiative: str) -> Identity | None:
    """Read the launch envelope, refusing malformed or mismatched identity."""
    name = env.get("COS_SPECIALIST", "")
    if not name:
        return None
    home, job = env.get("COS_SPECIALIST_HOME", ""), env.get("COS_JOB", "")
    if home != (initiative or "owner") or not all(re.fullmatch(r"[A-Za-z0-9_-]+", v) for v in (name, home, job)):
        raise ValueError("invalid specialist launch identity")
    return Identity(name, home, job)


def may_message(sender: Peer, recipient: Peer) -> str:
    """Allow only the same initiative manager or the manager who opened the job."""
    if recipient.role == "manager" and (not sender.initiative or recipient.id == sender.opened_by):
        return ""
    if recipient.role == "initiative-manager" and sender.initiative and sender.initiative == recipient.initiative:
        return ""
    return "a specialist messages only its initiative manager or the manager that opened it"
