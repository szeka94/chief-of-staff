"""Collect the problems reported by the installed home checks."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import Callable, cast


def problems(home: Path, folder: Path, load: Callable[[str], ModuleType], *, only: str | None = None) -> list[str]:
    """Ask each public check module in the folder, in name order.

    With `only`, an initiative's name, leave out what is wrong in another initiative's files.
    """
    found: list[str] = []
    for path in sorted(folder.glob("[a-z]*.py")):
        if path.is_file():
            check = cast(Callable[[Path], list[str]], load(f"checks.{path.stem}").problems)
            found.extend(check(home))
    if only is None:
        return found
    others, own = f"{home / 'initiatives'}/", f"{home / 'initiatives' / only}/"
    return [problem for problem in found if problem.startswith(own) or not problem.startswith(others)]
