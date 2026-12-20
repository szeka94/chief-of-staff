"""Register `context`: a manager's whole startup context, which the hub's instructions can't carry."""

from __future__ import annotations

from functools import partial
from pathlib import Path

from skillstore import context

from .base import CODE, HubBase, Refused, _schema, _specs
from .catalog import ToolSpec

PART = 60_000  # characters a reply holds: well inside Claude Code's limit on one tool result
DESCRIPTION = (
    "Your full startup context: mission, charter, your playbook, your startup procedure, your local "
    "procedures and the current state. Call it at startup and after a compaction; the hub's instructions "
    "only carry a short card. A long context comes in parts: call again with the part it names."
)


def own_context(session: HubBase) -> bool:
    """A manager or initiative manager in its own home, which has records to compose."""
    home = session.inst.home
    own = not session.session_home or Path(session.session_home).resolve() == home.resolve()
    return bool(session.manages and not session.opened_by and own and (home / "mission.md").is_file())


def split(text: str, size: int = PART) -> list[str]:
    """Parts of at most `size` characters, cut after a line where one ends in reach."""
    parts = []
    while len(text) > size:
        cut = text.rfind("\n", 0, size) + 1 or size
        parts.append(text[:cut])
        text = text[cut:]
    return [*parts, text]


def read(session: HubBase, part: int = 1) -> str:
    """One part of the composed context, saying when there is more."""
    try:
        parts = split(context.compose(session.inst.home, CODE, profile=False))
    except (OSError, ValueError) as exc:
        raise Refused(f"the context can't be composed: {exc}") from None
    if type(part) is not int or not 1 <= part <= len(parts):
        raise Refused(f"part is between 1 and {len(parts)}")
    text = parts[part - 1].rstrip()
    if part < len(parts):
        text += f"\n\n(Part {part} of {len(parts)}: call context with part {part + 1} for the rest.)"
    return text


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Offer `context` only where the instructions carry the card instead of the records."""
    if not own_context(session):
        return {}
    schema = _schema(
        {"part": {"type": "integer", "minimum": 1, "description": "which part, when it says there is more"}}, []
    )
    return _specs([("context", DESCRIPTION, schema, partial(read, session))])
