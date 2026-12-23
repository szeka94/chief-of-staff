"""Register `review_guide`: how a worker, Claude's or Codex's, reviews its own change."""

from __future__ import annotations

import hub

from .base import CODE, HubBase, _schema, _specs
from .catalog import ToolSpec


def review_guide() -> str:
    """The text of the review-change skill, which a worker in another repo doesn't have."""
    text = (CODE / ".claude/skills/review-change/SKILL.md").read_text(encoding="utf-8")
    return text.split("---", 2)[2].strip()


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Offer it to workers."""
    if session.role != hub.AGENT:
        return {}
    says = "How to review your own change. Load it before you open a pull request, and do what it says."
    return _specs([("review_guide", says, _schema({}, []), review_guide)])
