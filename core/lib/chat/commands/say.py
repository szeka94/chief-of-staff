"""Type the owner's words into a thread's terminal: what the chat window's composer calls."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

import attention
import place
from chat import reply
from chat import say as chat_say
from herdr import Herdr

NAME = "say"
HELP = "type the owner's text into a thread's terminal (the window's token only; pass --text=TEXT)"


def arguments(parser: ArgumentParser) -> None:
    """The thread, the text, the window's token and the output format."""
    parser.add_argument("thread", help="manager, or an initiative's name")
    parser.add_argument("--text", required=True, help="what the owner typed; give it as --text=TEXT")
    parser.add_argument("--panel-token", default="", help="the window's token: without it nothing is sent")
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """{"sent": true}, or {"sent": false, "reason"} and exit 1 when it was refused."""
    try:
        at = place.current(home)
        to = chat_say.say(
            home, args.thread, args.text, args.panel_token, herdr=Herdr(at), token_path=at.herdr_home / attention.TOKEN
        )
    except (OSError, ValueError) as exc:
        reply(args, {"sent": False, "reason": str(exc)}, f"not sent: {exc}")
        return 1
    reply(args, {"sent": True}, f"sent to {chat_say.thread_name(args.thread)} ({to})")
    return 0
