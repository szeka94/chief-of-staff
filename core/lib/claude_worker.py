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


def _top(folder: Path) -> Path:
    """The checkout this folder is in, or the folder itself."""
    return next((at for at in (folder, *folder.parents) if (at / ".git").exists()), folder)


def _same_anywhere(servers: Mapping[str, launcher_servers.Server], folder: Path) -> str:
    """These servers as text, without where the launcher was started."""
    text = json.dumps(servers, sort_keys=True, ensure_ascii=False)
    for at in (folder, _top(folder)):
        text = text.replace(json.dumps(str(at), ensure_ascii=False)[1:-1], "<here>")
    return text


def args(ini: Initiative, folder: Path, machine: Mapping[str, str]) -> list[str]:
    """The arguments that keep it to its own tool servers; none unless `worker_servers` is set.

    A launcher may take its list of servers from the folder it starts in. In a worktree the branch decides
    what that file says, so then the worker doesn't start. The launcher is asked, since most are scripts: once
    there, and once in the initiative's own folder, since it may pass on what the file says without its name.
    """
    own, here, home = ini.worker_args(), folder.resolve(), ini.folder.resolve()
    if not own or here == home:
        return own
    env = {**machine, **ini.env}
    named, servers = launcher_servers.loaded(ini.launcher, here, env)
    root = _top(here) if _top(here) != _top(home) else here
    # A link in the worktree can be replaced, and one elsewhere can lead there.
    inside = [path for path in named if any(p.is_relative_to(root) for p in (_at(path), path.resolve()))]
    if inside:
        raise ValueError(
            f"worker_servers is set, but {ini.launcher} takes its tool servers from the worker's own checkout "
            f"({inside[0]}), where a branch can change them: let it name a file outside, or take the line out"
        )
    if _same_anywhere(servers, here) != _same_anywhere(launcher_servers.loaded(ini.launcher, home, env)[1], home):
        raise ValueError(
            f"worker_servers is set, but {ini.launcher} loads other tool servers in {here} than in {home}, so a "
            "branch may decide which: let it take them from one place, or take the line out"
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
