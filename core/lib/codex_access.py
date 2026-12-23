"""What a Codex worker may do without asking, beyond Codex's own sandbox and the owner's settings.

Codex lets a worker write in its folder and asks for the rest. The report its brief asks for goes to
the initiative's notes, so that folder is opened. Git data never is, not even a linked worktree's
own: git run there later, outside the sandbox, trusts it. A worker that can write it can choose that
git's settings (`commondir`), which name programs to run, or have it write through a link into any
file (the reflog, the commit message). So a commit in a linked worktree asks.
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


def folders(notes: Path) -> list[Path]:
    """The folders a worker may write besides its own; making those that are missing."""
    reports = notes.resolve() / "reports"
    reports.mkdir(exist_ok=True)
    return [reports.resolve()]
