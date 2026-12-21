"""Find managers whose hub is gone or updated under it: tell initiative managers, raise the owner's items.

It also keeps each initiative in one space: a second space under an initiative's name (a stack CLI's
own) has its running tabs moved into the initiative's, and closes (space_merge.py). A fleet keeper
runs this every minute or so.
"""

from __future__ import annotations

import datetime
import json
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TextIO

import clock
import hub
import hub_gone
import instance
import space_merge
from herdr import Herdr, HerdrError

NAME = "hub-check"
HELP = ("managers whose cos hub is gone or updated under it: tell initiative managers, raise the manager's item; "
        "merge a second space under an initiative's name into its own")


def spool(home: Path) -> hub.Spool:
    """The spool of the machine this home runs on: initiative managers read their messages there."""
    return hub.Spool(hub.default_spool(instance.place_for(home)))


def arguments(parser: ArgumentParser) -> None:
    """Add the dry-run and output options."""
    parser.add_argument(
        "--dry-run", action="store_true", help="say what is gone or doubled; raise, merge and close nothing",
    )
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, _root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Exit 0 when every running manager has its hub, 1 when one doesn't, 2 when Herdr can't say."""
    herdr = Herdr()
    if not herdr.available():
        err.write("cos hub-check: no Herdr to look in; nothing checked\n")
        return 2
    try:
        gone = hub_gone.find(home, herdr, clock.sleep)
        merged, doubled = _spaces(herdr, home, dry_run=args.dry_run)
    except HerdrError as exc:
        err.write(f"cos hub-check: Herdr: {exc}; nothing checked\n")
        return 2
    now = datetime.datetime.fromtimestamp(clock.now(), tz=datetime.timezone.utc).astimezone().replace(tzinfo=None)
    done = hub_gone.Outcome() if args.dry_run else hub_gone.report(home, gone, now, spool(home))
    if args.json:
        record = {
            "gone": [
                {"agent": g.label, "terminal": g.terminal, "why": g.why, "fix": g.fix, "updated": g.updated}
                for g in gone
            ],
            "told": [g.label for g in done.told],
            "raised": done.raised,
            "closed": done.closed,
            "doubled": doubled,
            "merged": [{"initiative": m.initiative, "into": m.into, "moved": m.moved, "closed": m.closed,
                        "left": m.left} for m in merged],
        }
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
    else:
        lines = [g.line() for g in gone]
        lines += [f"told {g.label} ({g.terminal}) to restart itself" for g in done.told]
        lines += [f"raised {ident} in Attention" for ident in done.raised]
        lines += [f"closed {ident} in Attention" for ident in done.closed]
        lines += [f"{ini}: {len(ids)} spaces answer to its space: {', '.join(ids)}" for ini, ids in doubled.items()]
        lines += [line for m in merged for line in m.lines()]
        out.writelines(line + "\n" for line in lines)
    return 1 if gone else 0


def _spaces(herdr: Herdr, home: Path, *, dry_run: bool) -> tuple[list[space_merge.Merged], dict[str, list[str]]]:
    """Merge each initiative's second space (only say which are doubled, on a dry run)."""
    spaces = hub.own_spaces(home)
    if dry_run:
        return [], space_merge.doubled(herdr, spaces)
    return space_merge.merge_all(herdr, spaces), {}
