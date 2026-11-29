#!/usr/bin/env python3
"""Questions for the owner, kept until answered (the record is described in core/lib/asks.py).

    ask.py add --question Q --recommended R --record-to WHERE [--why W] [--done-when CMD]
               [--origin core|install|manager] [--id ID]
                                   a new ask in asks/<id>.toml; the ask_owner source takes it to
                                   the next briefing
    ask.py list                    the open asks and where each stands
    ask.py done <id> [--answer T]  the owner answered and the answer is saved where record_to says;
                                   refused while the ask's done_when check still fails
    ask.py snooze <id> [3d | --until YYYY-MM-DD]
                                   "later": not asked again before then (default 3 days)
    ask.py drop <id>               "skip": closed without an answer
    ask.py seed                    add core's default asks (core/asks/) not yet here; skips any
                                   whose done_when already passes. Run by the setup

Closed asks move to asks/closed/. Commit asks/ by explicit path after each change.
The repo is found from this file's place (or $MANAGER_HOME), like core/bin/signals.py.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

HOME = Path(os.environ.get("MANAGER_HOME") or Path(os.path.abspath(__file__)).parents[2])
sys.path.insert(0, str(HOME / "core" / "lib"))

import asks  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add")
    add.add_argument("--question", required=True)
    add.add_argument("--recommended", required=True)
    add.add_argument("--record-to", required=True)
    add.add_argument("--why", default="")
    add.add_argument("--done-when", default="")
    add.add_argument("--origin", default="manager")
    add.add_argument("--id", default="")
    sub.add_parser("list")
    done = sub.add_parser("done")
    done.add_argument("id")
    done.add_argument("--answer", default="")
    snooze = sub.add_parser("snooze")
    snooze.add_argument("id")
    snooze.add_argument("days", nargs="?", default=f"{asks.SNOOZE_DAYS}d", help="Nd, e.g. 3d")
    snooze.add_argument("--until", default="")
    drop = sub.add_parser("drop")
    drop.add_argument("id")
    sub.add_parser("seed")
    args = ap.parse_args(argv)
    today = asks.today()

    try:
        if args.cmd == "add":
            ask = asks.new(args.question, args.recommended, args.record_to, why=args.why,
                           done_when=args.done_when, origin=args.origin, ask_id=args.id, on=today)
            if asks.exists(HOME, ask["id"]):
                print(f"ask: {ask['id']} exists already (open or closed); pick another --id", file=sys.stderr)
                return 1
            path = asks.save(HOME, ask)
            print(f"added {ask['id']}: {path.relative_to(HOME)}")
        elif args.cmd == "list":
            open_asks = asks.open_asks(HOME)
            for ask in open_asks:
                print(f"{ask['id']}: {ask['question']} (recommended: {ask['recommended']}) "
                      f"· {asks.describe(ask, today)}")
            if not open_asks:
                print("no open asks")
        elif args.cmd == "done":
            ask = asks.find(HOME, args.id)
            if ask["done_when"] and not asks.done_passes(HOME, ask):
                print(f"ask: {ask['id']} is not recorded yet: save the answer in {ask['record_to']} "
                      f"first (its check `{ask['done_when']}` still fails)", file=sys.stderr)
                return 1
            path = asks.close(HOME, ask, "done", answer=args.answer, on=today)
            print(f"done {ask['id']}: {path.relative_to(HOME)}")
        elif args.cmd == "snooze":
            ask = asks.find(HOME, args.id)
            if args.until:
                until = args.until
            else:
                m = re.fullmatch(r"(\d+)d", args.days)
                if not m or int(m.group(1)) < 1:
                    print(f"ask: snooze for Nd (e.g. 3d) or --until YYYY-MM-DD, not {args.days!r}",
                          file=sys.stderr)
                    return 2
                until = asks.days_from(today, int(m.group(1)))
            if until <= today:
                print(f"ask: --until must be after today ({today})", file=sys.stderr)
                return 2
            asks.save(HOME, asks.snooze(ask, until))
            note = f"; snoozed {ask['snoozes']} times, so the reminder asks whether to drop it" \
                if ask["snoozes"] >= asks.DROP_AFTER else ""
            print(f"snoozed {ask['id']} until {until}{note}")
        elif args.cmd == "drop":
            ask = asks.find(HOME, args.id)
            path = asks.close(HOME, ask, "dropped", on=today)
            print(f"dropped {ask['id']}: {path.relative_to(HOME)}")
        elif args.cmd == "seed":
            created = asks.seed(HOME, HOME / "core" / "asks", on=today)
            print(f"seeded: {', '.join(created)}" if created else "seeded: nothing new")
    except (KeyError, ValueError) as exc:
        print(f"ask: {exc.args[0] if exc.args else exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
