"""Type the owner's words into a thread's terminal: what the chat window's composer calls."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

import attention
import place
from chat import images, owner, reply
from chat import say as chat_say
from herdr import Herdr

NAME = "say"
HELP = "type the owner's text into a thread's terminal (the window's token only; pass --text=TEXT)"


def arguments(parser: ArgumentParser) -> None:
    """The thread, the text, the window's token and the output format."""
    parser.add_argument("thread", help="manager, or an initiative's name")
    parser.add_argument("--text", required=True, help="what the owner typed; give it as --text=TEXT")
    parser.add_argument(
        "--image", action="append", default=[], help="an image the window kept (`image`), sent after the text"
    )
    parser.add_argument("--panel-token", default="", help="the window's token: without it nothing is sent")
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """{"sent": true}, or {"sent": false, "reason"} and exit 1 when it was refused."""
    try:
        at = place.current(home)
        try:
            herdr_home = owner.herdr_home(home, at.herdr_home)  # the window's, never the caller's environment's
        except ValueError as exc:
            raise ValueError(f"only the chat window may type into an agent's terminal: {exc}") from None
        # Only images the window kept, each checked before anything is typed; their paths follow the words.
        text = chat_say.with_images(args.text, images.checked(herdr_home, args.image)) if args.image else args.text
        to = chat_say.say(
            home, args.thread, text, args.panel_token, herdr=Herdr(at), token_path=herdr_home / attention.TOKEN
        )
    except (OSError, ValueError) as exc:
        reply(args, {"sent": False, "reason": str(exc)}, f"not sent: {exc}")
        return 1
    reply(args, {"sent": True}, f"sent to {chat_say.thread_name(args.thread)} ({to})")
    return 0
