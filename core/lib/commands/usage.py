"""`cos usage`: who spent what, per initiative and agent role, from the agents' own logs."""

from __future__ import annotations

import json
from argparse import ArgumentParser, Namespace
from dataclasses import asdict
from pathlib import Path
from typing import TextIO

import clock
import paths
import place
from herdr import Herdr, HerdrError
from usage import report, service, text

NAME = "usage"
HELP = "tokens and API-equivalent cost by initiative and agent role, and what is expensive"


def arguments(parser: ArgumentParser) -> None:
    """The window, the initiative, the format."""
    parser.add_argument("--window", choices=report.WINDOWS, default="7d", help="today, 7d (default) or 30d")
    parser.add_argument("--since", default="", help="instead of --window: from this date (2026-12-01)")
    parser.add_argument("--initiative", default="", help="only this initiative's")
    parser.add_argument("--json", action="store_true", help="the report as data")


def _labeled(home: Path) -> dict[str, dict[str, str]]:
    """The live registry, when Herdr is up: it places conversations the ledger doesn't have yet."""
    try:
        herdr = Herdr(place.current(home))
        return herdr.labeled() if herdr.available() else {}
    except (HerdrError, OSError, ValueError):
        return {}


def run(args: Namespace, _root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Print the report."""
    try:
        ask = service.Ask(args.window, args.since, args.initiative)
        data = service.collect(home, paths.machine()[0], clock.now(), ask, _labeled(home))
    except ValueError as exc:
        err.write(f"cos usage: {exc}\n")
        return 1
    out.write((json.dumps(asdict(data), ensure_ascii=False, indent=1) if args.json else text.render(data)) + "\n")
    return 0
