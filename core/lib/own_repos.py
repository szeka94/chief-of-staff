"""An initiative's own GitHub repos and the branch its pull requests go into.

The manager's home keeps them in `bin/projects.toml`, one `[projects.<initiative>]` table:

    repos = [{ name = "acme/shop", bases = ["dev"], release = ["main"] }]
    merge_into = ["dev"]    # the bases when a repo names none

A repo with no base here can be read, never pushed to.

    codex = false             # no Codex worker in this initiative
    codex_closed = ["app/"]   # or: they work there, but never push a change to these paths
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

import toml_lite

FILE = "bin/projects.toml"
NAME = re.compile(r"[A-Za-z0-9][\w.-]*/[\w.-]+")
PATH = re.compile(r"[^/*?\\][^*?\\]*")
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


def closed_to_codex(manager_home: Path, initiative: str) -> list[str]:
    """The paths a Codex worker of this initiative may not push a change to.

    Raises ValueError when it may have no Codex worker, and when a `codex…` setting can't be read: a
    mistake there must not open anything.
    """
    path = manager_home / FILE
    projects = toml_lite.loads(path.read_text(encoding="utf-8")).get("projects") if path.is_file() else None
    table = projects.get(initiative) if isinstance(projects, dict) else None
    rules = {k: v for k, v in table.items() if k.startswith("codex")} if isinstance(table, dict) else {}
    on, closed = rules.pop("codex", True), rules.pop("codex_closed", [])
    named = isinstance(closed, list) and all(isinstance(p, str) and PATH.fullmatch(p) for p in closed)
    if rules or not isinstance(on, bool) or not named or any(".." in p.split("/") for p in closed):
        raise ValueError(
            f"{path}: [projects.{initiative}] takes codex = true or false, and codex_closed = a list of paths "
            'from the repo\'s top, like "app/" (no patterns)'
        )
    if not on:
        raise ValueError(f"Codex workers are off for {initiative} ({FILE}): use another harness")
    return closed


def of_remote(url: str, repos: list[Repo]) -> Repo | None:
    """The initiative's repo a git remote points at."""
    match = REMOTE.fullmatch(url.strip())
    name = match.group(1).lower() if match else ""
    return next((repo for repo in repos if repo.name.lower() == name), None)
