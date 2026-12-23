"""The folder in an initiative's reports that belongs to one Codex worker, and the repositories in it.

While a worker's command runs, its sandbox keeps an empty `.git` there. It stays when the worker is
killed. A `.git` with something in it, or one deeper down, is the worker's own: git, run by a manager
in the home, would run what its settings say.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

PREFIX = "codex-"  # so a worktree's name never leads to a folder of the managers' own


def folder(notes: Path, worktree: Path) -> Path:
    """Where the worker in this worktree writes its reports."""
    return (notes / "reports").resolve() / f"{PREFIX}{worktree.resolve().name}"


def holding(path: Path) -> Path | None:
    """The worker's folder this path is in, if any."""
    for at in (path, *path.parents):
        if at.name.startswith(PREFIX) and at.parent.name == "reports":
            return at
    return None


def _repositories(own: Path) -> Iterator[Path]:
    for at, folders, files in os.walk(own):
        if ".git" in folders or ".git" in files:
            yield Path(at) / ".git"
        folders[:] = [name for name in folders if name != ".git"]


def planted(own: Path) -> list[Path]:
    """The repositories the worker left; the empty `.git` of its sandbox isn't one."""
    return [git for git in _repositories(own) if git.parent != own or not empty(git)]


def empty(git: Path) -> bool:
    """Whether this is the `.git` with nothing in it that a sandbox puts there."""
    try:
        return git.is_dir() and not git.is_symlink() and not any(git.iterdir())
    except OSError:  # gone since, or closed
        return not git.exists()


def tidy(own: Path) -> None:
    """Take away the empty `.git` a killed sandbox left. One with something in it stays."""
    with suppress(OSError):
        (own / ".git").rmdir()


def warning(own: Path) -> str:
    """What to say of a worker's folder that holds a repository; nothing when it doesn't."""
    found = planted(own)
    if not found:
        return ""
    return (
        f"{found[0].parent} is a repository a Codex worker left, whose settings can run code. Run no git over "
        f"{own}, no `git add` or `git status` of a folder above it either. Don't delete it: the owner decides"
    )
