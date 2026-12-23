"""Where a Codex worker may work: only in a git worktree of its own.

It writes everything in its folder with nobody watching. The initiative's own folder holds what runs
outside the sandbox: its Claude launcher and that launcher's settings, its services, the owner's shell.
"""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Iterator, Mapping
from pathlib import Path

import initiative
import worker_git
from initiative import Initiative

HOW = "open it in a git worktree of its own (git worktree add <folder> -b feat/<name> <base>), as folder"
WORDS = re.compile(r"[^\s\"'`;|&()<>=,]+")  # a command line's words, and what stands after a `=`
LINKS_MAX = 40


def _hops(path: Path) -> Iterator[Path]:
    """The path, each link on the way to the real file, and that file."""
    for _ in range(LINKS_MAX):
        yield path
        yield path.parent.resolve() / path.name
        if not path.is_symlink():
            break
        path = path.parent / path.readlink()
    yield path.resolve()


def _named(line: str, base: Path, search: str) -> Iterator[Path]:
    """Every file or folder a command line names: a path, or a program on PATH."""
    for said in WORDS.findall(line):
        word = said.replace("${HOME}", "~").replace("$HOME", "~")
        if "/" in word:
            yield base / (Path(word).expanduser() if word.startswith("~/") else word)
        elif found := shutil.which(word, path=search):
            yield Path(found).absolute()
        else:
            yield base / word


def _used_by(ini: Initiative, env: Mapping[str, str]) -> Iterator[Path]:
    """What is run or read for this initiative outside a worker's sandbox."""
    yield from (ini.notes, ini.folder)
    parts = ini.parts.values()
    for base, own, lines in (
        (ini.folder, ini.env, [ini.launcher]),
        *((p.folder, p.env, [p.launcher, p.run, p.up, p.stop, p.health, p.logs]) for p in parts),
    ):
        yield base
        search = own.get("PATH", env.get("PATH", ""))
        yield from (Path(entry) for entry in search.split(os.pathsep) if entry)
        for line in (*lines, *own.values()):
            yield from _named(line, base, search)


def _run_outside(root: Path, ini: Initiative, env: Mapping[str, str]) -> Iterator[Path]:
    yield root
    others = [initiative.load(root, name) for name in initiative.names(root) if name != ini.name]
    for one in (ini, *others):
        yield from _used_by(one, env)


def _clones(ini: Initiative, env: Mapping[str, str]) -> set[Path]:
    """The git data of the initiative's own clones: its folder, its repos, or the clones right in its folder."""
    own = [ini.folder.resolve(), *(repo.resolve() for repo in ini.repos)]
    found = {dirs[1] for folder in own if (dirs := worker_git.git_dirs(folder, env))}
    if not found and ini.folder.is_dir():
        found = {dot.resolve() for dot in ini.folder.glob("*/.git") if dot.is_dir() and not dot.is_symlink()}
    return found


def _worktrees(clone: Path) -> Iterator[Path]:
    """The folders of this clone's linked worktrees, as the clone itself has them."""
    for note in clone.glob("worktrees/*/gitdir"):
        yield Path(note.read_text(encoding="utf-8").strip()).parent.resolve()


def check(root: Path, ini: Initiative, folder: Path, env: Mapping[str, str]) -> None:
    """Refuse a folder that isn't a linked worktree, or holds something that later runs outside the sandbox."""
    folder = folder.resolve()
    dirs = worker_git.git_dirs(folder, env)
    if dirs is None or dirs[0] == dirs[1]:
        raise ValueError(f"{folder} is not a git worktree, and a Codex worker writes there unwatched: {HOW}")
    clones = _clones(ini, env)
    if dirs[1] not in clones or dirs[0].parent != dirs[1] / "worktrees":
        raise ValueError(f"{folder} is not a worktree of a clone of {ini.name}: {HOW}")
    for other in (tree for clone in clones for tree in _worktrees(clone) if tree != folder):
        # Another worker may write there, and could put a link in this one's place.
        if folder.is_relative_to(other) or other.is_relative_to(folder):
            raise ValueError(f"{folder} and the worktree {other} are one inside the other: {HOW}")
    for path in _run_outside(root, ini, env):
        for at in _hops(path):
            if at.is_relative_to(folder):
                raise ValueError(f"{at} is used outside a worker's sandbox, and {folder} holds it: {HOW}")
