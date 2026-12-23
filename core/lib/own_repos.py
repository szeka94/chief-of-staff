"""An initiative's own GitHub repos and the branch its pull requests go into.

The manager's home keeps them in `bin/projects.toml`, one `[projects.<initiative>]` table:

    repos = [{ name = "acme/shop", bases = ["dev"], release = ["main"] }]
    merge_into = ["dev"]    # the bases when a repo names none

A repo with no base here can be read, never pushed to.

    codex = false             # no Codex worker in this initiative
    codex_closed = ["app/"]   # or: they work there, but never push a change to these paths

A repo under several projects has the `codex` rules of all of them.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

import toml_lite

FILE = "bin/projects.toml"
NAME = re.compile(r"[A-Za-z0-9][\w.-]*/[\w.-]+")
REMOTE = re.compile(r"(?:git@github\.com:|ssh://git@github\.com/|https://github\.com/)([^/\s]+/[^/\s]+?)(?:\.git)?/?")


class Repo(NamedTuple):
    """One repo; `base` is empty when nothing says where its pull requests go."""

    name: str
    base: str


def _texts(value: object) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def load(manager_home: Path, initiative: str) -> list[Repo]:
    """The initiative's repos; none when the file or its table is missing."""
    path = manager_home / FILE
    if not path.is_file():
        return []
    projects = toml_lite.loads(path.read_text(encoding="utf-8")).get("projects")
    table = projects.get(initiative) if isinstance(projects, dict) else None
    rows = table.get("repos") if isinstance(table, dict) else None
    if not isinstance(table, dict) or not isinstance(rows, list):
        return []
    found = []
    for row in rows:
        name = row.get("name") if isinstance(row, dict) else None
        if isinstance(name, str) and NAME.fullmatch(name):
            release = _texts(row.get("release"))
            bases = [b for b in _texts(row.get("bases")) or _texts(table.get("merge_into")) if b not in release]
            found.append(Repo(name, bases[0] if bases else ""))
    return found


def _is_path(path: object) -> bool:
    """A path from the repo's top as git writes it: no patterns, no empty or dot parts, no outer spaces."""
    if not isinstance(path, str) or re.search(r"[*?\\]", path):
        return False
    parts = path.removesuffix("/").split("/")
    return all(part == part.strip() and part not in ("", ".", "..") for part in parts)


def _rule(path: Path, name: str, table: dict[str, object]) -> list[str]:
    """The paths one project's table closes; ValueError when it closes all, or can't be read."""
    rules = {k: v for k, v in table.items() if k.strip().casefold().startswith("codex")}
    on, closed = rules.pop("codex", True), rules.pop("codex_closed", [])
    if rules or not isinstance(on, bool) or not isinstance(closed, list) or not all(map(_is_path, closed)):
        raise ValueError(
            f"{path}: [projects.{name}] takes codex = true or false, and codex_closed = a list of paths "
            'from the repo\'s top, like "app/" (no patterns)'
        )
    if not on:
        raise ValueError(f"Codex workers are off for {name} ({FILE}): use another harness")
    return closed


def _lists(table: dict[str, object], repo: str) -> bool:
    rows = table.get("repos")
    names = [row.get("name") for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    return repo.casefold() in [name.casefold() for name in names if isinstance(name, str)]


def closed_to_codex(manager_home: Path, initiative: str, repo: str = "") -> list[str]:
    """The paths a Codex worker of this initiative may not push a change to, in `repo` when it is known.

    A repo listed under several projects has the rules of all of them. Raises ValueError when no Codex
    worker may be there, and when a `codex…` setting can't be read: a mistake must not open anything.
    """
    path = manager_home / FILE
    projects = toml_lite.loads(path.read_text(encoding="utf-8")).get("projects") if path.is_file() else None
    closed: list[str] = []
    for name, table in projects.items() if isinstance(projects, dict) else ():
        own = name.casefold() == initiative.casefold()
        if isinstance(table, dict) and (own or (repo and _lists(table, repo))):
            closed.extend(_rule(path, name, table))
    return closed


def of_remote(url: str, repos: list[Repo]) -> Repo | None:
    """The initiative's repo a git remote points at."""
    match = REMOTE.fullmatch(url.strip())
    name = match.group(1).lower() if match else ""
    return next((repo for repo in repos if repo.name.lower() == name), None)
