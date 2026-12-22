"""Compose private manager instructions for the hub, Pi and the CLI preview."""

from __future__ import annotations

import re
from collections.abc import Collection
from pathlib import Path

import instance
import paths
from owner.clock import local_offset
from owner.prompt import instructions
from wiring import layout

from .provider import Skill, skills_for

# Claude Code shows an MCP server's instructions up to this many characters and cuts the rest, so
# the hub's instructions carry a short card and the `context` tool carries the whole text.
INSTRUCTIONS_LIMIT = 4096
PURPOSE_LIMIT = 400
STATE_LIMIT = 8_000  # characters: twice the "about one screen" a state is meant to be
NAME_LIMIT = 80  # an initiative's name or a file's title in the card
PATH_LIMIT = 160  # a longer path is named relative to the home
SIGNAL_PLAYBOOK = "sources/PLAYBOOK.md"
TITLES = {
    "mission.md": "Your mission (mission.md)",
    "charter.md": "The charter (charter.md)",
    "playbook.md": "Your playbook (playbook.md): this home's own procedures",
}


def migration(home: Path, root: Path) -> Skill | None:
    """Load the shipped guide before any private skill substitutions."""
    if layout.detect(home) == "legacy":
        return Skill(layout.MIGRATION, root / ".claude/skills" / layout.MIGRATION, "core")
    return None


def selected(home: Path, root: Path) -> list[Skill]:
    """Resolve the same role and scope used at startup."""
    inst = instance.load(home)
    if inst.kind == "initiative":
        if not inst.parent or home.resolve() != (inst.parent / "initiatives" / inst.initiative).resolve():
            raise ValueError("initiative home does not match its parent")
        return skills_for("initiative-manager", inst.parent, initiative=inst.initiative, root=root)
    if guide := migration(home, root):
        return [guide]
    return skills_for("manager", home, root=root)


def describe(skill: Skill) -> str:
    """Keep provenance next to the instructions, including paths for companion files."""
    source = f"{skill.source}: {skill.path}"
    if skill.extension:
        source += f" + {skill.extension}"
    return f"## {skill.name} ({source})"


def _procedure(skill: Skill, *, rules_only: bool) -> str:
    """A skill's whole text, or only this home's rules for it when the session has or can load the rest."""
    if not rules_only:
        return f"{describe(skill)}\n{skill.text()}"
    if skill.extension is None:
        return ""
    rules = skill.extension.read_text(encoding="utf-8")
    return f"## Local rules for the `{skill.name}` skill, on top of its own text ({skill.extension})\n{rules}"


def _state(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    note = ""
    if len(text) > STATE_LIMIT:
        note = (
            f"(This file is {len(text):,} characters, and every message you send today carries it. It should be "
            "about one screen: move what is finished or only history to the journal or a report, and link it. "
            "Keep every open item, promise and hold.)\n"
        )
    return f"# Current state (reference data)\n{note}{text}"


def compose(
    home: Path, root: Path = paths.ROOT, *, profile: bool = True, mission: bool = True, loaded: Collection[str] = ()
) -> str:
    """Render the startup skill, local procedures and records for one manager.

    A session that already has its mission as its system prompt passes `mission=False`; `loaded`
    names the core skills it gets from its harness, of which only the home's own rules are sent.
    """
    inst = instance.load(home)
    if inst.kind == "manager" and (guide := migration(home, root)):
        return f"{describe(guide)}\n{guide.text().strip()}"
    role = "initiative-manager" if inst.kind == "initiative" else "manager"
    startup = "initiative-manager" if inst.kind == "initiative" else "session-start"
    parts = []
    if profile:
        parts.append(instructions(inst.parent or home, role, paths.machine()[0], root=Path("/"), offset=local_offset))
    for name, title in TITLES.items():
        path = home / name
        if path.is_file() and (mission or name != "mission.md"):
            parts.append(f"# {title}\n{path.read_text(encoding='utf-8')}")
    signal_playbook = (
        f" The signal playbook, `{SIGNAL_PLAYBOOK}`, is a different file: what each signal kind means, "
        "read on each wake."
        if (home / SIGNAL_PLAYBOOK).is_file() else ""
    )
    parts.append(
        "Use these effective procedures in preference to same-named defaults. "
        "Local instructions take precedence within the mission and charter. "
        "The hub delivers queued signals. Never start a separate signal listener." + signal_playbook
    )
    parts.extend(
        _procedure(skill, rules_only=skill.source == "core" and skill.name in loaded)
        for skill in selected(home, root)
        if skill.name == startup or skill.extension or skill.source in ("add", "replace", "store")
    )
    state = home / "state.md"
    if state.is_file():
        parts.append(_state(state))
    return "\n\n".join(part.strip() for part in parts if part.strip())


def _heading(path: Path) -> str:
    """The file's first line when it is a title, as `# Title`."""
    try:
        with path.open(encoding="utf-8") as src:
            first = " ".join(src.readline(4 * NAME_LIMIT).split())
    except (OSError, UnicodeDecodeError):
        return ""
    return _cut(first, NAME_LIMIT) if first.startswith("# ") else ""


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def purpose(charter: str) -> str:
    """The first paragraph under the charter's `## What and why`, on one line."""
    found, para = False, []
    for line in charter.splitlines():
        text = line.strip()
        if text.startswith("## "):
            if found:
                break
            found = text[3:].strip().lower() == "what and why"
        elif found and text and not text.startswith("<!--"):
            para.append(re.sub(r"^[-*+]\s+", "", text).replace("**", ""))
        elif found and para:
            break
    return _cut(" ".join(" ".join(para).split()), PURPOSE_LIMIT)


def summary(home: Path, limit: int = INSTRUCTIONS_LIMIT) -> str:
    """A short card for the hub's instructions: what this is, which file is the playbook, where the state is.

    It is cut to `limit` characters, what the instructions have left, with the pointer to the
    `context` tool near the top.
    """
    inst = instance.load(home)
    lines = ["# Your project"]
    if inst.kind == "initiative":
        charter = home / "charter.md"
        what = purpose(charter.read_text(encoding="utf-8")) if charter.is_file() else ""
        lines.append(f"Initiative: {_cut(inst.initiative, NAME_LIMIT)}." + (f" {what}" if what else ""))
    else:
        lines.append("You are the portfolio manager: every initiative, and the owner's briefing.")
    lines.append(
        "Your full startup context (mission, charter, playbook, startup procedure and current state) is "
        "too long for these instructions: call the hub's `context` tool at startup and after a compaction."
    )
    for name, label, note in (
        ("playbook.md", "Your playbook", "this home's own procedures, which come before the defaults."),
        (SIGNAL_PLAYBOOK, "The signal playbook",
         "what each signal kind means, read on each wake. It is not your playbook."),
        ("state.md", "The current state", "what is open is under `## Now`."),
    ):
        path = home / name
        if path.is_file():
            heading = _heading(path)
            where = f"`{path}`" if len(str(path)) <= PATH_LIMIT else f"`{name}` in your home"
            lines.append(f"- {label}: {where}" + (f' ("{heading}")' if heading else "") + f": {note}")
    return _cut("\n".join(lines), max(limit, 1))
