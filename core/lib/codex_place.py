"""Where a Codex worker may work: only in a git worktree of its own.

It writes everything in its folder with nobody watching. The initiative's own folder holds what runs
outside the sandbox: its Claude launcher and that launcher's settings, its services, the owner's shell.
"""

from __future__ import annotations

import errno
import os
import re
import shutil
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import NamedTuple

import initiative
import own_repos
import worker_git
from initiative import Initiative

HOW = "open it in a git worktree of its own (git worktree add <folder> -b feat/<name> <base>), as folder"
WORDS = re.compile(r"[^\s\"'`;|&()<>=,]+")  # a command line's words, and what stands after a `=`
LINKS_MAX = 40


class Use(NamedTuple):
    """A path that something outside a worker's sandbox runs or reads, and what does. It never names a value."""

    path: Path
    by: str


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


def _used_by(ini: Initiative, env: Mapping[str, str]) -> Iterator[Use]:
    """What is run or read for this initiative outside a worker's sandbox."""
    yield from (Use(ini.notes, f"{ini.name}'s notes"), Use(ini.folder, f"{ini.name}'s own folder"))
    parts = ini.parts.values()
    for name, base, own, lines in (
        (ini.name, ini.folder, ini.env, [ini.launcher]),
        *(
            (f"{ini.name}'s {p.name}", p.folder, p.env, [p.launcher, p.run, p.up, p.stop, p.health, p.logs])
            for p in parts
        ),
    ):
        yield Use(base, f"the folder of {name}")
        search = own.get("PATH", env.get("PATH", ""))
        yield from (Use(Path(entry), f"the PATH of {name}") for entry in search.split(os.pathsep) if entry)
        for said, what in ((lines, "a command"), (own.values(), "a variable")):
            for line in said:
                yield from (Use(path, f"{what} of {name}") for path in _named(line, base, search))


def _run_outside(root: Path, ini: Initiative, env: Mapping[str, str]) -> Iterator[Use]:
    yield Use(root, "the manager's home")
    others = [initiative.load(root, name) for name in initiative.names(root) if name != ini.name]
    for one in (ini, *others):
        yield from _used_by(one, env)


def _is_in(use: Use, folder: Path) -> bool:
    try:
        return any(at.is_relative_to(folder) for at in _hops(use.path))
    except (OSError, RuntimeError, ValueError) as exc:  # their text has the value: it may be a key
        if isinstance(exc, OSError) and exc.errno == errno.ENAMETOOLONG:
            return False  # no file can have it
        raise ValueError(f"{use.by} names a path that can't be followed: {type(exc).__name__}") from None


def _clones(root: Path, ini: Initiative, env: Mapping[str, str]) -> set[Path]:
    """The git data of the initiative's own clones, in places where no worker can put one.

    Its folder, its `repos` and the clones right in its folder; one right beside it only when it is
    a repo that `bin/projects.toml` gives the initiative.
    """
    here, listed = ini.folder.resolve(), own_repos.load(root, ini.name)
    own = [here, *(repo.resolve() for repo in ini.repos)]
    found = {dirs[1] for folder in own if (dirs := worker_git.git_dirs(folder, env))}
    for dot in (*here.glob("*/.git"), *here.parent.glob("*/.git")):
        if dot.is_symlink() or dot.parent.is_symlink() or not dot.is_dir():
            continue
        if dot.parent.parent == here or worker_git.repo_name(dot.parent, env, listed):
            found.add(dot.resolve())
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
    clones = _clones(root, ini, env)
    if dirs[1] not in clones or dirs[0].parent != dirs[1] / "worktrees":
        raise ValueError(f"{folder} is not a worktree of a clone of {ini.name}: {HOW}")
    for other in (tree for clone in clones for tree in _worktrees(clone) if tree != folder):
        # Another worker may write there, and could put a link in this one's place.
        if folder.is_relative_to(other) or other.is_relative_to(folder):
            raise ValueError(f"{folder} and the worktree {other} are one inside the other: {HOW}")
    try:
        worker_git.Tree(folder, env, []).branch()
    except worker_git.NotAllowedError as exc:  # else its first commit is refused, with the work done
        raise ValueError(f"{folder}: {exc}. Rename it (git branch -m feat/<name>), or {HOW}") from None
    for use in _run_outside(root, ini, env):
        if _is_in(use, folder):
            raise ValueError(f"{use.by} uses something in {folder}, outside a worker's sandbox: {HOW}")
