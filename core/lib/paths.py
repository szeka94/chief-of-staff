"""Find the code's root and the one manager home a command acts on."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Union

ROOT = Path(__file__).resolve().parents[2]
_Path = Union[str, Path]


class NoHomeError(RuntimeError):
    """Package code was invoked without a home."""


NoHome = NoHomeError


def kind(root: Path = ROOT) -> str:
    """Distinguish a clone (including a Git worktree) from a package."""
    return "clone" if (root / ".git").exists() else "package"


def home(
    explicit: _Path | None = None,
    called: _Path | None = None,
    env: Mapping[str, str] = os.environ,
    root: Path = ROOT,
    *,
    pointer: Path | None = None,
) -> Path:
    """Prefer an explicit home, the environment, the call path, then a clone root.

    The package pointer is reserved for packaging; this release never reads it.
    """
    del pointer
    selected = explicit or env.get("MANAGER_HOME")
    if selected:
        return Path(selected)
    if called:
        # Normalise relative invocations without following the home's core link.
        script = Path(os.path.normpath(Path(called).absolute()))
        if script.parent.name == "bin" and script.parent.parent.name == "core":
            called_home = script.parents[2]
            if called_home != root:
                return called_home
    if kind(root) == "clone":
        return root
    raise NoHome("no install found: run `cos install`, or pass --home")
