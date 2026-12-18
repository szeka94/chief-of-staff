"""Dock a thread's chat as a tab in its space, or take a docked chat away (--undock).

A space with a view (core/lib/views/) has its chat there.
"""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

import attention
import hub
import instance
from chat import dock, reply, settings, threads
from herdr import Herdr, HerdrError

NAME = "dock"
HELP = "give a thread's space its chat tab (made once, beside the agent's tab); --undock takes it away"


def arguments(parser: ArgumentParser) -> None:
    """The thread, whether to show it, and the output format."""
    parser.add_argument("thread", nargs="?", help="an id from chat.py threads")
    parser.add_argument("--terminal", help="open the session bound to this live Herdr terminal address")
    parser.add_argument("--focus", action="store_true", help="show the chat tab")
    parser.add_argument(
        "--undock", action="store_true", help="close its chat tab and any chat pane beside its terminal"
    )
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """{"docked": tab id}, or {"docked": null} with chat off; --undock: {"closed": [what was closed]}."""
    attention.check_home(home)
    if bool(args.thread) == bool(args.terminal) or (args.terminal and args.undock):
        raise ValueError("give a thread id, or --terminal to open a live agent session")
    ui = Herdr(instance.place_for(home))
    try:
        if args.terminal:
            if not settings.enabled(home):
                raise ValueError("chat is off")
            at = instance.place_for(home)
            found = threads.directory(home, ui)
            term = found.get(args.terminal.strip())
            if term is None:
                raise ValueError("no live agent at that Herdr terminal address")
            if term.role in (hub.MANAGER, hub.INITIATIVE_MANAGER):
                args.thread = threads.MANAGER if term.role == hub.MANAGER else term.initiative
                if (
                    ui.labels_of(term.id).get("cos.role") != term.role
                    or threads.resolve(home, found, args.thread).agent is not term
                ):
                    raise ValueError("this terminal is not the selected manager for its chat")
            else:
                th = threads.agent_thread(term, at.hub_dir)
                if th is None:
                    raise ValueError("this terminal has no supported, bound chat session")
                args.thread = th.id
        if args.undock:
            closed = dock.undock(home, ui, args.thread)
            reply(args, {"closed": closed}, "; ".join(closed) or f"{args.thread} had no chat docked")
            return 0
        tab = dock.dock(home, ui, args.thread, focus=args.focus)
    except HerdrError as exc:
        raise ValueError(f"Herdr: {exc}") from None
    reply(args, {"docked": tab}, f"chat docked for {args.thread} ({tab})" if tab else "chat is off: nothing docked")
    return 0
