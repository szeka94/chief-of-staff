"""Inspect the manager startup context without starting a session."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TextIO

import instance
from skillstore import context

NAME = "context"
HELP = "print the effective manager context"


def arguments(parser: ArgumentParser) -> None:
    """Default to the current manager home."""
    parser.add_argument("initiative", nargs="?")
    parser.add_argument("--home", type=Path)


def _scope(home: Path, initiative: str) -> Path:
    homes = instance.initiative_managers(instance.load(home).parent or home)
    if initiative not in homes:
        raise ValueError(f"unknown initiative manager: {initiative}")
    return homes[initiative]


def run(args: Namespace, root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Resolve a known home and show the same instructions the hub uses."""
    try:
        if args.initiative:
            home = _scope(home, args.initiative)
        if args.cmd == "context":
            print(context.compose(home, root), file=out)
        else:
            for skill in context.selected(home, root):
                print(context.describe(skill), file=out)
                if args.effective:
                    print(skill.text(), file=out)
    except (ValueError, OSError) as exc:
        print(f"cos {args.cmd}: {exc}", file=err)
        return 1
    return 0
