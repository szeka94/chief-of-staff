"""Register `context`: a manager's whole startup context, which the hub's instructions can't carry."""

from __future__ import annotations

import json
from functools import partial
from pathlib import Path

from hub import INITIATIVE_MANAGER, MANAGER
from skillstore import context
from specialists import store

from .base import CODE, HubBase, Refused, _schema, _specs
from .catalog import ToolSpec

# Characters a reply holds. Claude Code saves a longer tool result to a file and shows its first 2 KB:
# replies of 49.6k characters came through whole, ones of 50.9k did not.
PART = 40_000
STARTUP = {MANAGER: "session-start", INITIATIVE_MANAGER: "initiative-manager"}
DESCRIPTION = (
    "Your startup context: charter, your playbook, your local procedures and the current state, with the "
    "mission and startup procedure when this session doesn't have them already. Call it at startup and after "
    "a compaction; the hub's instructions only carry a short card. A long context comes in parts: call again "
    "with the part it names. full: everything, repeated or not."
)


def own_context(session: HubBase) -> bool:
    """A manager or initiative manager in its own home, which has records to compose."""
    home = session.inst.home
    own = not session.session_home or Path(session.session_home).resolve() == home.resolve()
    return bool(session.manages and not session.opened_by and own and (home / "mission.md").is_file())


def has_mission(session: HubBase) -> bool:
    """Whether Claude Code runs this session as the home's agent, whose system prompt is mission.md."""
    if session.claude_session is None or session.role not in STARTUP:
        return False
    claude = session.inst.home / ".claude"
    try:
        settings = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
        agent = (claude / "agents" / f"{session.role}.md").resolve(strict=True)
    except (OSError, ValueError):
        return False
    named = isinstance(settings, dict) and settings.get("agent") == session.role
    return named and agent == (session.inst.home / "mission.md").resolve()


def loaded_skills(session: HubBase, folder: Path) -> set[str]:
    """The core skills Claude Code gives this session from its home, as the framework ships them.

    A project's own skill of the same name (`folder` is where the session runs) wins over the
    home's, so one with another text doesn't count: a manager that runs in a checkout of the
    framework would otherwise follow that checkout's older procedures.
    """
    if session.claude_session is None:
        return set()
    core = store.core_skills(CODE)
    found = set()
    for path in core.glob("*/SKILL.md"):
        name = path.parent.name
        text = path.read_bytes()
        try:
            same = (session.inst.home / ".claude/skills" / name / "SKILL.md").read_bytes() == text
            nearer = [place / ".claude/skills" / name / "SKILL.md" for place in (folder, *folder.parents)]
            if same and all(other.read_bytes() == text for other in nearer if other.is_file()):
                found.add(name)
        except OSError:
            continue
    return found


def split(text: str, size: int = PART) -> list[str]:
    """Parts of at most `size` characters, cut after a line where one ends in reach."""
    parts = []
    while len(text) > size:
        cut = text.rfind("\n", 0, size) + 1 or size
        parts.append(text[:cut])
        text = text[cut:]
    return [*parts, text]


def _compose(session: HubBase, *, full: bool) -> str:
    if full:
        return context.compose(session.inst.home, CODE, profile=False)
    mission, loaded = not has_mission(session), loaded_skills(session, Path.cwd())
    text = context.compose(session.inst.home, CODE, profile=False, mission=mission, loaded=loaded)
    startup = STARTUP.get(session.role or "", "")
    left = [] if mission else ["your mission (it is your system prompt)"]
    if startup in loaded:
        left.append(f"the `{startup}` skill (load it with the Skill tool if you haven't)")
    if left:
        text = f"Left out, because this session has it: {' and '.join(left)}. `full: true` shows all.\n\n{text}"
    return text


def read(session: HubBase, part: int = 1, *, full: bool = False) -> str:
    """One part of the composed context, saying when there is more."""
    try:
        parts = split(_compose(session, full=full))
    except (OSError, ValueError) as exc:
        raise Refused(f"the context can't be composed: {exc}") from None
    if type(part) is not int or not 1 <= part <= len(parts):
        raise Refused(f"part is between 1 and {len(parts)}")
    text = parts[part - 1].rstrip()
    if part < len(parts):
        same = " and full" if full else ""
        text += f"\n\n(Part {part} of {len(parts)}: call context with part {part + 1}{same} for the rest.)"
    return text


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """Offer `context` only where the instructions carry the card instead of the records."""
    if not own_context(session):
        return {}
    schema = _schema(
        {"part": {"type": "integer", "minimum": 1, "description": "which part, when it says there is more"},
         "full": {"type": "boolean", "description": "also what this session has already"}}, []
    )
    return _specs([("context", DESCRIPTION, schema, partial(read, session))])
