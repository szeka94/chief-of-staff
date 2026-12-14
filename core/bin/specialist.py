#!/usr/bin/env python3
"""Inspect specialist classes and onboard them to an initiative or the owner."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from specialists import interface, registry
from specialists.store import HomeRef


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, help="manager home (defaults to MANAGER_HOME or the call path)")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="list classes in the manager home's store")
    commands.add_parser("dry-run", help="check a class with its own sample interface").add_argument("name")
    for action, help_text in (
        ("status", "show class or interface availability"),
        ("approve", "record the owner's yes from Attention"),
        ("onboard", "record the task to prepare a home's interface"),
        ("check", "run the class check against a home's interface"),
        ("suspend", "make an approved home unavailable until it passes a check"),
    ):
        command = commands.add_parser(action, help=help_text)
        command.add_argument("name")
        command.add_argument(
            "target", metavar="initiative|owner", nargs="?" if action in {"status", "approve"} else None
        )
        if action == "approve":
            command.add_argument("--attention", required=True, help="id of the answered approval item")
        if action == "onboard":
            command.add_argument("--task", required=True, help="interface task, relative to the manager home")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse the command and pass the selected home and current time to the registry."""
    args = _parser().parse_args(argv)
    try:
        ref = HomeRef.parse(args.target) if getattr(args, "target", None) else None
        command = registry.Command(
            args.action, getattr(args, "name", ""), ref, getattr(args, "task", ""), getattr(args, "attention", "")
        )
        home = paths.home(args.home, called=__file__, env=os.environ).absolute()
        ok, message = registry.execute(
            home, command, registry.Run(interface.run_process, datetime.now(timezone.utc).isoformat(), Path.home())
        )
    except (OSError, ValueError, paths.NoHome, RecursionError) as exc:
        print(f"specialist.py: {exc}", file=sys.stderr)
        return 2
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
