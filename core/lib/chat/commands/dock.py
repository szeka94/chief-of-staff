"""Dock a thread's chat as a tab in its space, or take a docked chat away (--undock).

A space with a view (core/lib/views/) has its chat there.
"""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

import attention
import instance
from chat import dock, reply
from herdr import Herdr, HerdrError

NAME = "dock"
HELP = "give a thread's space its chat tab (made once, beside the agent's tab); --undock takes it away"


def arguments(parser: ArgumentParser) -> None:
    """The thread, whether to show it, and the output format."""
    parser.add_argument("thread", help="manager, or an initiative's name")
    parser.add_argument("--focus", action="store_true", help="show the chat tab")
    parser.add_argument(
        "--undock", action="store_true", help="close its chat tab and any chat pane beside its terminal"
    )
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """{"docked": tab id}, or {"docked": null} with chat off; --undock: {"closed": [what was closed]}."""
    attention.check_home(home)
    try:
        if args.undock:
            closed = dock.undock(home, Herdr(instance.place_for(home)), args.thread)
            reply(args, {"closed": closed}, "; ".join(closed) or f"{args.thread} had no chat docked")
            return 0
        tab = dock.dock(home, Herdr(instance.place_for(home)), args.thread, focus=args.focus)
    except HerdrError as exc:
        raise ValueError(f"Herdr: {exc}") from None
    reply(args, {"docked": tab}, f"chat docked for {args.thread} ({tab})" if tab else "chat is off: nothing docked")
    return 0
