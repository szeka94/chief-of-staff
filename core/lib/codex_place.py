"""Where a Codex worker may work: only in a git worktree of its own.

It writes everything in its folder with nobody watching. The initiative's own folder holds what runs
outside the sandbox: its Claude launcher and that launcher's settings, its services, the owner's shell.
"""

from __future__ import annotations

import shlex
import shutil
from collections.abc import Iterator, Mapping
from pathlib import Path

import worker_git
from initiative import Initiative

HOW = "open it in a git worktree of its own (git worktree add <folder> -b feat/<name> <base>), as folder"


def _run_outside(root: Path, ini: Initiative, env: Mapping[str, str]) -> Iterator[Path]:
    """What is run or read for this initiative outside a worker's sandbox."""
    yield from (root, ini.notes, ini.folder)
    for part in ini.parts.values():
        yield part.folder
    for line in (ini.launcher, *(part.launcher for part in ini.parts.values())):
        words = shlex.split(line)
        found = shutil.which(words[0], path=env.get("PATH")) if words else None
        if found:
            yield from (Path(found).absolute(), Path(found))


def check(root: Path, ini: Initiative, folder: Path, env: Mapping[str, str]) -> None:
    """Refuse a folder that isn't a linked worktree, or holds something that later runs outside the sandbox."""
    folder = folder.resolve()
    dirs = worker_git.git_dirs(folder, env)
    if dirs is None or dirs[0] == dirs[1]:
        raise ValueError(f"{folder} is not a git worktree, and a Codex worker writes there unwatched: {HOW}")
    for path in _run_outside(root, ini, env):
        for at in (path, path.resolve()):
            if at.is_relative_to(folder):
                raise ValueError(f"{at} is used outside a worker's sandbox, and {folder} holds it: {HOW}")
