#!/usr/bin/env python3
"""Run, inspect or publish to the manager's opt-in signals bus."""

from __future__ import annotations

import argparse
import os
import signal
import sys
import time
from collections.abc import Sequence
from contextlib import suppress
from datetime import date
from pathlib import Path
from threading import Event
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from bus import schedule, service
from bus.levels import IMPORTANT, LEVELS
from flat_toml import loads


def _duration(text: str) -> float:
    try:
        return schedule.parse(f"every {text}").interval
    except ValueError:
        raise argparse.ArgumentTypeError("use a duration such as 30s, 5m or 2h") from None


def _timezone(home: Path) -> ZoneInfo:
    owner = home / "owner.toml"
    if owner.is_file():
        configured = loads(owner.read_text(encoding="utf-8")).get("timezone")
        if configured:
            if not isinstance(configured, str):
                raise ValueError("owner.toml: timezone must name a time zone")
            return ZoneInfo(configured)
    with suppress(OSError, ValueError, ZoneInfoNotFoundError):
        if name := os.environ.get("TZ", "").removeprefix(":"):
            return ZoneInfo(name)
    with suppress(OSError, ValueError, ZoneInfoNotFoundError):
        return ZoneInfo(Path("/etc/timezone").read_text(encoding="utf-8").strip())
    with suppress(OSError, ValueError), Path("/etc/localtime").open("rb") as local:
        return ZoneInfo.from_file(local)
    return ZoneInfo("UTC")


def _days(value: str) -> int:
    days = int(value)
    if days < 1:
        raise argparse.ArgumentTypeError("days must be positive")
    return days


def _date(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError("use a date like 2030-04-01") from None


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--home", type=Path, default=argparse.SUPPRESS, help="the manager home")
    ap = argparse.ArgumentParser(description=__doc__, parents=[parent])
    commands = ap.add_subparsers(dest="command", required=True)
    for name, help_text in (("run", "run the service"), ("tick", "poll once")):
        poll = commands.add_parser(name, help=help_text, parents=[parent])
        poll.add_argument("--pretend-slept", type=_duration, default=0, metavar="DURATION")
    commands.add_parser("status", help="read the last service snapshot", parents=[parent])
    emit = commands.add_parser("emit", help="classify and append an event", parents=[parent])
    emit.add_argument("--kind", required=True)
    emit.add_argument("--text", required=True)
    emit.add_argument("--action", default="")
    emit.add_argument("--level", choices=LEVELS, default=IMPORTANT)
    emit.add_argument("--key")
    emit.add_argument("--source", default="emit")
    emit.add_argument("--fact", action="append", default=[], metavar="k=v")
    approve = commands.add_parser("approve", help="approve the current program hash", parents=[parent])
    approve.add_argument("target")
    commands.add_parser("fixtures", help="check branch fixtures", parents=[parent])
    replay = commands.add_parser("replay", help="compare a candidate tree over logged events", parents=[parent])
    replay.add_argument("--days", type=_days, help="limit replay to the last N days (default: all history)")
    replay.add_argument("--tree", type=Path, metavar="FILE", help="candidate tree (default: the current tree)")
    digest = commands.add_parser("digest", help="summarize a local calendar day", parents=[parent])
    digest.add_argument("--date", type=_date, metavar="YYYY-MM-DD", help="local day to summarize (default: yesterday)")
    tree = commands.add_parser("tree", help="draw the install's decision tree", parents=[parent])
    tree.add_argument("--mermaid", action="store_true")
    return ap.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Parse the command and pass explicit machine dependencies to the bus."""
    args = _parse(argv)
    try:
        home = paths.home(explicit=getattr(args, "home", None), called=__file__)
        tz = _timezone(home)
    except (OSError, ValueError, ZoneInfoNotFoundError, paths.NoHomeError) as exc:
        print(f"cos-bus: {exc}", file=sys.stderr)
        return 1
    ctx = service.ServiceEnv(home, paths.ROOT, time.time, time.sleep, tz, os.environ)
    if args.command != "run":
        return service.run_cli(args, ctx)
    stop = Event()
    # Finish the current tick before unlocking, even if a source is still running.
    previous = signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        return service.run_cli(args, ctx, stop=stop)
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    sys.exit(main())
