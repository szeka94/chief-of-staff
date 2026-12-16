"""Open a file in the viewer beside a thread's chat, as the chat's View button does: what an agent
runs to show the owner a file (a split right of the chat, replacing that tab's viewer)."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

import attention
import instance
from chat import dock, reply, threads
from herdr import Herdr, HerdrError

NAME = "view"
HELP = "show a file (markdown, PDF, image, text) in the viewer beside a thread's chat, replacing the one there"


def arguments(parser: ArgumentParser) -> None:
    """The file, the thread whose chat it opens beside, whether to show that tab, the output format."""
    parser.add_argument("path", help="the file to show")
    parser.add_argument("--thread", default=threads.MANAGER, help="manager (default), or an initiative's name")
    parser.add_argument("--focus", action="store_true", help="also show the chat's tab")
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """{"tab", "pane": the chat's pane, "path": the file's absolute path}."""
    attention.check_home(home)
    path = Path(args.path).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"no file at {path}")
    try:
        out = dock.view(home, Herdr(instance.place_for(home)), args.thread, str(path), focus=args.focus)
    except HerdrError as exc:
        raise ValueError(f"Herdr: {exc}") from None
    reply(args, out, f"{path} shown beside {args.thread}'s chat")
    return 0
