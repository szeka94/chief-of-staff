"""What a Codex worker may do without asking, beyond Codex's own sandbox and the owner's settings.

Codex lets a worker write in its folder and asks for the rest. Two things every worker does fall
outside: a commit in a linked git worktree (git keeps its data in the main clone) and the report its
brief asks for (it goes to the initiative's notes). Both are opened here, folder by folder. Never
opened: the clone's hooks and config, its checkout, other groups of branches, and the network, so a
push, a merge or anything else outward still asks.
"""

from __future__ import annotations

import json
from pathlib import Path

# `answer` is left out: it records a decision as the owner's.
HUB_TOOLS = (
    "send",
    "list_agents",
    "read_messages",
    "raise",
    "attention",
    "progress",
    "feedback_guide",
    "feedback",
)


def hub_tools() -> str:
    """The MCP server settings that let these hub tools run without a prompt, as TOML."""
    return "{" + ",".join(f'{json.dumps(name)}={{approval_mode="approve"}}' for name in HUB_TOOLS) + "}"


def _read(path: Path, prefix: str) -> str:
    try:
        said = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""
    return said.removeprefix(prefix) if said.startswith(prefix) else ""


def _commit_folders(folder: Path) -> list[Path]:
    """The parts of the main clone's .git that a commit on this worktree's branch writes.

    Nothing for a plain clone, a detached head, or a branch without a group (`main`): its folder
    holds every branch. The worker can write its worktree's git data, so what is read there never
    leads outside the clone's branches.
    """
    said = _read(folder / ".git", "gitdir: ")
    data = Path(said).resolve() if Path(said).is_absolute() else folder / said
    group = Path(_read(data / "HEAD", "ref: refs/heads/")).parent
    if not said or data.parent.name != "worktrees" or group.is_absolute() or not group.parts or ".." in group.parts:
        return []
    common = data.parent.parent
    folders = [common / "objects", data, common / "refs/heads" / group, common / "logs/refs/heads" / group]
    if any(path.resolve() != path for path in folders):
        return []
    for path in folders[2:]:  # packing the branches removes their folder
        path.mkdir(parents=True, exist_ok=True)
    return folders


def folders(notes: Path, folder: Path) -> list[Path]:
    """The folders a worker in `folder` may write besides its own; making those that are missing."""
    reports = notes.resolve() / "reports"
    reports.mkdir(exist_ok=True)
    return [reports.resolve(), *_commit_folders(folder.resolve())]
