#!/usr/bin/env python3
"""Inspect specialist classes and onboard them to an initiative or the owner."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from specialists import interface, listing, registry
from specialists.store import HomeRef


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, help="manager home (defaults to MANAGER_HOME or the call path)")
    commands = parser.add_subparsers(dest="action", required=True)
    lister = commands.add_parser("list", help="list classes in the manager home's store")
    lister.add_argument("--json", action="store_true", help="each class, its state in one home, where it is ready")
    where = lister.add_mutually_exclusive_group()
    where.add_argument("--space", default=None, help="a Herdr space id: its initiative (the manager's: the owner)")
    where.add_argument("--target", metavar="initiative|owner", help="the home to say each class's state in")
    commands.add_parser("dry-run", help="check a class with its own sample interface").add_argument("name")
    opener = commands.add_parser(
        "open", help="open a job as a tab in the home's space (the window's Run; open_agent with specialist)"
    )
    opener.add_argument("target", metavar="initiative|owner")
    opener.add_argument("name")
    opener.add_argument("--job", default="", help="a prepared job (default: a new one that asks for its inputs)")
    opener.add_argument("--task", help="a new job's brief (default: ask the owner what the job is)")
    opener.add_argument("--tab", default="", help="the tab's name (default: the job's)")
    opener.add_argument("--setup", action="store_true", help="open the class's setup in that home instead of a job")
    opener.add_argument("--json", action="store_true", help='print {"ok": ..., "message": ...}')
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


def _open(home: Path, args: argparse.Namespace) -> tuple[bool, str]:
    """The hub's own open_agent, as the manager: one launch path for the window and the agents."""
    hub, hubtools = import_module("hub"), import_module("hubtools")
    session = hubtools.Hub(home, me=os.environ.get("HC_TERMINAL_ID", ""), role=hub.MANAGER)
    initiative = "" if args.target == "owner" else args.target
    try:
        if args.setup:
            return True, session.open_agent(initiative, specialist=args.name, setup=True)
        fields = {"specialist": args.name, **({"job": args.job} if args.job else {})}
        return True, session.open_agent(initiative, tab=args.tab or None, task=args.task, **fields)
    except hubtools.Refused as exc:
        return False, str(exc)


def _space_home(home: Path, space: str) -> HomeRef | None:
    """The home a space belongs to: its initiative, the owner for the manager's, else none."""
    hub, place, herdr = import_module("hub"), import_module("place"), import_module("herdr")
    rows = hub.space_owners(herdr.Herdr(place.current(home)), home)
    row = next((r for r in rows if r["id"] == space), None)
    if row is None:
        return None
    if row["initiative"]:
        return HomeRef.for_initiative(row["initiative"])
    return HomeRef.owner() if row["name"] == hub.MANAGER_SPACE else None


def _list(home: Path, args: argparse.Namespace) -> dict[str, object]:
    """What the window's Specialists list shows (core/herdr/specialists)."""
    target = HomeRef.parse(args.target) if args.target else None
    ref = _space_home(home, args.space) if args.space else target
    at = datetime.now(timezone.utc).isoformat()
    run = registry.Run(interface.run_process, at, Path.home())
    rows = listing.rows(home, ref, run=run, user_home=Path.home())
    return {"space": args.space or "", "home": ref.label if ref else "", "classes": rows}


def main(argv: Sequence[str] | None = None) -> int:
    """Parse the command and pass the selected home and current time to the registry."""
    args = _parser().parse_args(argv)
    if args.action == "list" and args.json:
        try:
            print(json.dumps(_list(paths.home(args.home, called=__file__, env=os.environ).absolute(), args)))
        except (OSError, ValueError, paths.NoHome, RecursionError, import_module("herdr").HerdrError) as exc:
            print(json.dumps({"error": str(exc)}))
            return 1
        return 0
    if args.action == "open":
        try:
            ok, message = _open(paths.home(args.home, called=__file__, env=os.environ).absolute(), args)
        except (OSError, ValueError, paths.NoHome) as exc:
            ok, message = False, str(exc)
        print(json.dumps({"ok": ok, "message": message}) if args.json else message, file=sys.stdout if ok or
              args.json else sys.stderr)
        return 0 if ok else 1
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
