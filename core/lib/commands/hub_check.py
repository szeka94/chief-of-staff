"""Find managers whose hub is gone or updated under it: tell initiative managers, raise the owner's items."""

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
from herdr import Herdr, HerdrError

NAME = "hub-check"
HELP = "managers whose cos hub is gone or updated under it: tell initiative managers, raise the manager's item"


def spool(home: Path) -> hub.Spool:
    """The spool of the machine this home runs on: initiative managers read their messages there."""
    return hub.Spool(hub.default_spool(instance.place_for(home)))


def arguments(parser: ArgumentParser) -> None:
    """Add the dry-run and output options."""
    parser.add_argument("--dry-run", action="store_true", help="say what is gone; raise and close nothing")
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, _root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Exit 0 when every running manager has its hub, 1 when one doesn't, 2 when Herdr can't say."""
    herdr = Herdr()
    if not herdr.available():
        err.write("cos hub-check: no Herdr to look in; nothing checked\n")
        return 2
    try:
        gone = hub_gone.find(home, herdr, clock.sleep)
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
        }
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
    else:
        lines = [g.line() for g in gone]
        lines += [f"told {g.label} ({g.terminal}) to restart itself" for g in done.told]
        lines += [f"raised {ident} in Attention" for ident in done.raised]
        lines += [f"closed {ident} in Attention" for ident in done.closed]
        out.writelines(line + "\n" for line in lines)
    return 1 if gone else 0
