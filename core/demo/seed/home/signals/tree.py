"""The manager's starting tree for the demo."""

from __future__ import annotations

from pathlib import Path
from runpy import run_path


def build(path: Path) -> object:
    """Load the baseline branches next to this tree."""
    return run_path(str(path.with_name("tree_base.py")))["ROOT"]


ROOT = build(Path(__file__))
