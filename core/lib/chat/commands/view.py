"""Show the owner a file, as the chat's View button does.

With --overlay it goes on top of the thread's space view (core/lib/views/), until closed; else it
opens in the viewer split right of the thread's chat, replacing that tab's viewer.
"""

from __future__ import annotations

import contextlib
from argparse import ArgumentParser, Namespace
from pathlib import Path

import attention
import clock
import instance
import policy
import views
from chat import dock, reply, threads
from herdr import Herdr, HerdrError

NAME = "view"
HELP = "show a file (markdown, PDF, image, text) on top of a thread's view, or beside its chat"


def arguments(parser: ArgumentParser) -> None:
    """The file, the thread whose chat it opens beside, whether to show that tab, the output format."""
    parser.add_argument("path", nargs="?", default="", help="the file to show")
    parser.add_argument("--thread", default=threads.MANAGER, help="manager (default), or an initiative's name")
    parser.add_argument("--focus", action="store_true", help="also show the chat's tab")
    parser.add_argument("--overlay", action="store_true", help="on top of the thread's space view, until closed")
    parser.add_argument("--close", action="store_true", help="with --overlay: take the thread's overlay away (no path)")
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """{"tab", "pane": the chat's pane, "path": the file's absolute path}; with --overlay {"space", "path"}."""
    attention.check_home(home)
    if args.overlay:
        return _overlay(args, home)
    if args.close or not args.path:
        raise ValueError("give the file to show (--close is for --overlay)")
    path = Path(args.path).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"no file at {path}")
    try:
        out = dock.view(home, Herdr(instance.place_for(home)), args.thread, str(path), focus=args.focus)
    except HerdrError as exc:
        raise ValueError(f"Herdr: {exc}") from None
    reply(args, out, f"{path} shown beside {args.thread}'s chat")
    return 0


def _overlay(args: Namespace, home: Path) -> int:
    space = threads.resolve(home, None, args.thread).space
    herdr = Herdr(instance.place_for(home))
    if args.close:
        if args.path:
            raise ValueError("--close takes no file")
        closed = views.close(attention.herdr_home(), space)
        _sync(herdr)
        reply(
            args,
            {"space": space, "closed": closed},
            f"{space}: " + ("back to its view" if closed else "had nothing on top"),
        )
        return 0
    if not args.path:
        raise ValueError("give the file to show")
    path = Path(args.path).expanduser().resolve()
    if any(secret in path.parts for secret in policy.OWNER_SECRETS):
        raise ValueError("that file is the owner's secret: it is never shown")
    if not path.is_file():
        raise ValueError(f"no file at {path}")
    views.show(attention.herdr_home(), space, str(path), clock.now())
    _sync(herdr)
    reply(args, {"space": space, "path": str(path)}, f"{path} shown on top of {space}'s view")
    return 0


def _sync(herdr: Herdr) -> None:
    """Tell the header (it reads the file every few seconds anyway, and when the window starts)."""
    with contextlib.suppress(HerdrError):
        herdr.do(f"{views.MOD}.sync", {})
