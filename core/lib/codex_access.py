"""What a Codex worker may do without asking, beyond Codex's own sandbox and the owner's settings.

Codex lets a worker write in its folder and asks for the rest. Two things every worker does fall
outside: a commit in a linked git worktree (git keeps its data in the main clone) and the report its
brief asks for (it goes to the initiative's notes). Both are opened here, folder by folder. Never
opened: the clone's hooks and config, its checkout, other groups of branches, and the network, so a
push, a merge or anything else outward still asks.

Inside the opened folders, the files that tell git where to look stay read-only. A worker that could
rewrite `commondir` would choose the settings of the next git command run there outside its sandbox,
and git settings name programs to run.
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

PROFILE = "cos-worker"
# In a worktree's git data: where the clone, the worktree and the worktree's own settings are.
POINTERS = ("commondir", "gitdir", "config.worktree")

# The owner's git may record conflict resolutions (rerere) in the clone, which is closed: the commit
# would be made and still end in an error. Codex filters the environment, so its own setting says it.
GIT_ENV = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "rerere.enabled", "GIT_CONFIG_VALUE_0": "false"}


def hub_tools() -> str:
    """The MCP server settings that let these hub tools run without a prompt, as TOML."""
    return "{" + ",".join(f'{json.dumps(name)}={{approval_mode="approve"}}' for name in HUB_TOOLS) + "}"


def _read(path: Path, prefix: str) -> str:
    try:
        said = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""
    return said.removeprefix(prefix) if said.startswith(prefix) else ""


def _commit_folders(folder: Path) -> tuple[list[Path], list[Path]]:
    """What a commit on this worktree's branch writes in the main clone's .git, and what stays read-only there.

    Nothing for a plain clone, a detached head, or a branch without a group (`main`): its folder
    holds every branch. The worker can write its worktree's git data, so what is read there never
    leads outside the clone's branches.
    """
    said = _read(folder / ".git", "gitdir: ")
    data = Path(said).resolve() if Path(said).is_absolute() else folder / said
    group = Path(_read(data / "HEAD", "ref: refs/heads/")).parent
    if not said or data.parent.name != "worktrees" or group.is_absolute() or not group.parts or ".." in group.parts:
        return [], []
    common = data.parent.parent
    folders = [common / "objects", data, common / "refs/heads" / group, common / "logs/refs/heads" / group]
    if any(path.resolve() != path for path in folders):
        return [], []
    for path in folders[2:]:  # packing the branches removes their folder
        path.mkdir(parents=True, exist_ok=True)
    return folders, [*(data / name for name in POINTERS), common / "objects/info"]


def permissions(notes: Path, folder: Path) -> list[str]:
    """The Codex settings for a worker in `folder`: what it may write besides its own folder."""
    reports = notes.resolve() / "reports"
    reports.mkdir(exist_ok=True)
    opened, locked = _commit_folders(folder.resolve())
    rules = {str(path): "write" for path in [reports.resolve(), *opened]} | {str(path): "read" for path in locked}
    table = ",".join(f"{json.dumps(path, ensure_ascii=False)}={json.dumps(rule)}" for path, rule in rules.items())
    profile = f'permissions.{PROFILE}={{extends=":workspace",filesystem={{{table}}}}}'
    settings = [profile, f"default_permissions={json.dumps(PROFILE)}"]
    if opened:
        settings.extend(f"shell_environment_policy.set.{key}={json.dumps(value)}" for key, value in GIT_ENV.items())
    return [arg for setting in settings for arg in ("-c", setting)]
