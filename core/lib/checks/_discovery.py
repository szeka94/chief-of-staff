"""Collect the problems reported by the installed home checks."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import Callable, cast


def problems(home: Path, folder: Path, load: Callable[[str], ModuleType]) -> list[str]:
    """Ask each public check module in the folder, in name order."""
    found: list[str] = []
    for path in sorted(folder.glob("[a-z]*.py")):
        if path.is_file():
            check = cast(Callable[[Path], list[str]], load(f"checks.{path.stem}").problems)
            found.extend(check(home))
    return found
