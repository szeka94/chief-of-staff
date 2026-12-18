"""List manager threads, bound agent conversations and the team in the hub directory."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

import attention
import instance
from chat import reply, settings, threads
from herdr import Herdr

NAME = "threads"
HELP = "manager threads, bound agent conversations and the live team"


def arguments(parser: ArgumentParser) -> None:
    """Take only the output format."""
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """Report {enabled, threads, team}; with chat off, nothing is read."""
    attention.check_home(home)
    if not settings.enabled(home):
        reply(args, {"enabled": False, "threads": [], "team": []}, "chat is off ([chat] enabled = true turns it on)")
        return 0
    at = instance.place_for(home)
    found = threads.directory(home, Herdr(at))
    items = attention.items(attention.queue_dir(home))
    listed = [threads.listing(t, items, at.hub_dir) for t in threads.threads(home, found, at.hub_dir)]
    text = "\n".join(f"{t['id']:<16} {t['status'] or 'not running':<12} {t['open']} open" for t in listed)
    reply(args, {"enabled": True, "threads": listed, "team": threads.team(found, at.hub_dir)}, text)
    return 0
