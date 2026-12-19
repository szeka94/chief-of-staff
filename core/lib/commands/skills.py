"""Inspect the manager's skill selection and rendered procedures."""

from __future__ import annotations

from argparse import ArgumentParser

from .context import arguments as scope
from .context import run

__all__ = ["arguments", "run"]

NAME = "skills"
HELP = "list skills and their sources for a manager"


def arguments(parser: ArgumentParser) -> None:
    """Include the rendered instructions on request."""
    scope(parser)
    parser.add_argument("--effective", action="store_true")
