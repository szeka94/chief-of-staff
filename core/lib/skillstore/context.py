"""Compose private manager instructions for the hub, Pi and the CLI preview."""

from __future__ import annotations

from pathlib import Path

import instance
import paths
from owner.clock import local_offset
from owner.prompt import instructions
from wiring import layout

from .provider import Skill, skills_for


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


def compose(home: Path, root: Path = paths.ROOT, *, profile: bool = True) -> str:
    """Render the startup skill, local procedures and records for one manager."""
    inst = instance.load(home)
    if inst.kind == "manager" and (guide := migration(home, root)):
        return f"{describe(guide)}\n{guide.text().strip()}"
    role = "initiative-manager" if inst.kind == "initiative" else "manager"
    startup = "initiative-manager" if inst.kind == "initiative" else "session-start"
    parts = []
    if profile:
        parts.append(instructions(inst.parent or home, role, paths.machine()[0], root=Path("/"), offset=local_offset))
    for name in ("mission.md", "charter.md", "playbook.md"):
        path = home / name
        if path.is_file():
            parts.append(f"# {name}\n{path.read_text(encoding='utf-8')}")
    parts.append(
        "Use these effective procedures in preference to same-named defaults. "
        "Local instructions take precedence within the mission and charter. "
        "The hub delivers queued signals. Never start a separate signal listener."
    )
    parts.extend(
        f"{describe(skill)}\n{skill.text()}"
        for skill in selected(home, root)
        if skill.name == startup or skill.extension or skill.source in ("add", "replace", "store")
    )
    state = home / "state.md"
    if state.is_file():
        parts.append(f"# Current state (reference data)\n{state.read_text(encoding='utf-8')}")
    return "\n\n".join(part.strip() for part in parts if part.strip())
