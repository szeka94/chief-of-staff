"""What a Claude worker is started with beside its launcher, and what in its folder could undo that."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import launcher_servers
import paths
from initiative import Initiative

HUB_PROGRAM = "cos-mcp.py"


def _at(path: Path) -> Path:
    """Where the file itself is, not what it links to."""
    return path.parent.resolve() / path.name


def args(ini: Initiative, folder: Path, machine: Mapping[str, str]) -> list[str]:
    """The arguments that keep it to its own tool servers; none unless `worker_servers` is set.

    A launcher may take its list of servers from the folder it starts in. In a worktree the branch decides
    what that file says, so then the worker doesn't start. The launcher is asked, since most are scripts.
    """
    own = ini.worker_args()
    if own and folder.resolve() != ini.folder.resolve():
        named = launcher_servers.files(ini.launcher, folder, {**machine, **ini.env})
        root = folder.resolve()  # a link there can be replaced, and one elsewhere can lead there
        if inside := [path for path in named if any(p.is_relative_to(root) for p in (_at(path), path.resolve()))]:
            raise ValueError(
                f"worker_servers is set, but {ini.launcher} takes its tool servers from the worker's own folder "
                f"({inside[0]}), where a branch can change them: let it name a file outside, or take the line out"
            )
    return own


def resumed(ini: Initiative, folder: Path, harness: str) -> list[str]:
    """The same for a worker that is resumed, which no `cos check` came before."""
    if ini.problems:  # one may be the very line that keeps its workers to their own servers
        raise ValueError(f"{ini.name}: initiative.toml has {len(ini.problems)} problem(s): {'; '.join(ini.problems)}")
    return args(ini, folder, paths.machine()[0]) if harness == "claude" else []


def _rows(settings: Mapping[str, object], key: str) -> list[object] | None:
    rows = settings.get(key)
    return rows if isinstance(rows, list) else None


def _is_hub(row: object, server: str) -> bool:
    command = row.get("serverCommand") if isinstance(row, dict) else None
    named = isinstance(row, dict) and row.get("serverName") == server
    return named or (isinstance(command, list) and any(HUB_PROGRAM in str(word) for word in command))


def without_hub(folder: Path, user_home: Path, server: str) -> str:
    """A note for whoever opens it when Claude Code's settings would take the hub from it; empty otherwise."""
    for path in (*(folder / ".claude" / name for name in ("settings.json", "settings.local.json")),
                 user_home / ".claude/settings.json"):  # fmt: skip
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # not there, or not read by Claude Code either
        if not isinstance(settings, dict):
            continue
        allowed, denied = _rows(settings, "allowedMcpServers"), _rows(settings, "deniedMcpServers")
        if (allowed is not None and not any(_is_hub(row, server) for row in allowed)) or any(
            _is_hub(row, server) for row in denied or []
        ):
            return (
                f"\nIt probably has no hub: {path} doesn't allow the server {server!r} (allowedMcpServers, "
                "deniedMcpServers). Then it can't report or be messaged: look with read_agent"
            )
    return ""
