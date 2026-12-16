"""Say which initiative each Herdr space belongs to: what the window's Initiatives list nests by."""

from __future__ import annotations

import json
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TextIO

import hub
import place
from herdr import Herdr, HerdrError

NAME = "spaces"
HELP = "which initiative each Herdr space belongs to (the Initiatives list in the window)"


def arguments(parser: ArgumentParser) -> None:
    """Add the output format."""
    parser.add_argument("--json", action="store_true", help="print a JSON list")


def run(args: Namespace, root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Print every space, in Herdr's order, with its initiative and whether it is that one's own."""
    del root
    try:
        rows = hub.space_owners(Herdr(place.current(home)), home)
    except (HerdrError, OSError, ValueError) as exc:
        if args.json:
            out.write(json.dumps({"error": str(exc)}) + "\n")
        else:
            err.write(f"cos spaces: {exc}\n")
        return 1
    if args.json:
        out.write(json.dumps(rows, ensure_ascii=False) + "\n")
        return 0
    for row in rows:
        whose = row["initiative"] and (f"{row['initiative']} (its own)" if row["own"] else row["initiative"])
        out.write(f"{row['name']}: {whose or '-'}\n")
    return 0
