"""Agent names reported by Herdr for the supported harnesses."""

from __future__ import annotations

AGENT_NAMES = {"claude": "claude-code", "pi": "pi"}


def is_agent(name: object) -> bool:
    return name in AGENT_NAMES.values()
