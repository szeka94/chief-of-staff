"""Find managers whose hub is gone or updated under it: tell initiative managers, raise the owner's items.

It also says when feedback waits and Doctor is silent (core/lib/doctor_silence.py), and keeps one
Attention item open for it until Doctor runs again. That needs no Herdr, so it runs first.

And it keeps each initiative in one space: a second space under an initiative's name (a stack CLI's
own) has its running tabs moved into the initiative's, and closes (space_merge.py). A fleet keeper
runs this every minute or so.
"""

from __future__ import annotations

import datetime
import json
from argparse import ArgumentParser, Namespace
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

import clock
import doctor_silence
import hub
import hub_gone
import instance
import space_merge
from herdr import Herdr, HerdrError

NAME = "hub-check"
HELP = (
    "managers whose cos hub is gone or updated under it, and Doctor silent while feedback waits: "
    "tell initiative managers, raise the manager's items; merge a second space under an initiative's name"
)


@dataclass
class Items:
    """What the check did beyond finding gone hubs: Attention items, and spaces merged or doubled."""

    raised: list[str] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)
    merged: list[space_merge.Merged] = field(default_factory=list)
    doubled: dict[str, list[str]] = field(default_factory=dict)  # a dry run: initiative → its spaces' ids


def spool(home: Path) -> hub.Spool:
    """The spool of the machine this home runs on: initiative managers read their messages there."""
    return hub.Spool(hub.default_spool(instance.place_for(home)))


def arguments(parser: ArgumentParser) -> None:
    """Add the dry-run and output options."""
    parser.add_argument(
        "--dry-run", action="store_true", help="say what is gone or doubled; raise, merge and close nothing"
    )
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, _root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Exit 0 when every running manager has its hub, 1 when one doesn't, 2 when Herdr can't say.

    Doctor's silence is raised or closed either way; it doesn't change the exit code.
    """
    stamp = clock.now()
    now = datetime.datetime.fromtimestamp(stamp, tz=datetime.timezone.utc).astimezone().replace(tzinfo=None)
    silence = doctor_silence.find(home, stamp)
    raised, closed = ([], []) if args.dry_run else doctor_silence.report(home, silence, now)
    herdr = Herdr()
    if not herdr.available():
        err.write("cos hub-check: no Herdr to look in; no hub checked\n")
        _write(args, out, [], hub_gone.Outcome(), silence, Items(raised, closed))
        return 2
    try:
        gone = hub_gone.find(home, herdr, clock.sleep)
        spaces = _spaces(herdr, home, dry_run=args.dry_run)
    except HerdrError as exc:
        err.write(f"cos hub-check: Herdr: {exc}; no hub checked\n")
        _write(args, out, [], hub_gone.Outcome(), silence, Items(raised, closed))
        return 2
    done = hub_gone.Outcome() if args.dry_run else hub_gone.report(home, gone, now, spool(home))
    spaces.raised, spaces.closed = raised + done.raised, closed + done.closed
    _write(args, out, gone, done, silence, spaces)
    return 1 if gone else 0


def _spaces(herdr: Herdr, home: Path, *, dry_run: bool) -> Items:
    """Merge each initiative's second space (only say which are doubled, on a dry run)."""
    spaces = hub.own_spaces(home)
    if dry_run:
        return Items(doubled=space_merge.doubled(herdr, spaces))
    return Items(merged=space_merge.merge_all(herdr, spaces))


def _write(
    args: Namespace,
    out: TextIO,
    gone: list[hub_gone.Gone],
    done: hub_gone.Outcome,
    silence: doctor_silence.Silence | None,
    items: Items,
) -> None:
    if args.json:
        record = {
            "gone": [
                {"agent": g.label, "terminal": g.terminal, "why": g.why, "fix": g.fix, "updated": g.updated}
                for g in gone
            ],
            "doctor": None
            if silence is None
            else {"waiting": silence.waiting, "why": silence.why, "fix": silence.fix},
            "told": [g.label for g in done.told],
            "ignored": [g.label for g in done.ignored],
            "raised": items.raised,
            "closed": items.closed,
            "doubled": items.doubled,
            "merged": [
                {"initiative": m.initiative, "into": m.into, "moved": m.moved, "closed": m.closed, "left": m.left}
                for m in items.merged
            ],
        }
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
        return
    lines = [g.line() for g in gone] + ([silence.line()] if silence is not None else [])
    lines += [f"told {g.label} ({g.terminal}) to restart itself" for g in done.told]
    lines += [f"told the manager that {g.label} was asked twice to restart and didn't" for g in done.ignored]
    lines += [f"raised {ident} in Attention" for ident in items.raised]
    lines += [f"closed {ident} in Attention" for ident in items.closed]
    lines += [f"{ini}: {len(ids)} spaces answer to its space: {', '.join(ids)}" for ini, ids in items.doubled.items()]
    lines += [line for m in items.merged for line in m.lines()]
    out.writelines(line + "\n" for line in lines)
