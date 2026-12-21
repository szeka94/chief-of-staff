"""Provide the hub’s shell commands."""

from __future__ import annotations

import argparse
import os
import sys
from typing import TYPE_CHECKING, Callable

import agent_read
import paths

from .base import Refused
from .feedback_tools import HARNESSES, submit

if TYPE_CHECKING:
    from .server import Hub


def cli(argv: list[str], called: str, make_hub: Callable[..., Hub]) -> int:
    """`send`, `agents`, `read` and `feedback`, for an agent in Herdr that has a shell but not the hub's tools."""
    ap = argparse.ArgumentParser(prog="cos-mcp.py", description="The cos hub, from a shell.")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("agents", help="who you may message")
    s = sub.add_parser("send", help="message an agent")
    s.add_argument("to", help='an id from agents, "manager", or an initiative name')
    s.add_argument("text", nargs="+")
    s.add_argument("--kind", default="", help="between the manager and an initiative manager: the mailbox kind")
    s.add_argument("--title", default="", help="one short line (needed with --kind)")
    r = sub.add_parser("read", help="read a live agent as the manager or its initiative manager")
    r.add_argument("id", help="a live Herdr agent id")
    r.add_argument("--mode", choices=agent_read.MODES, default="clean")
    r.add_argument("--lines", type=int)
    r.add_argument("--turns", type=int, default=agent_read.READ_TURNS)
    f = sub.add_parser("feedback", help="file feedback for Doctor, as the hub's feedback tool does")
    f.add_argument("text", nargs="+", help="the observation, in the reporter's words")
    f.add_argument("--session", default="", help="the conversation's session id (default: this shell's)")
    f.add_argument("--initiative", default="")
    f.add_argument("--harness", choices=HARNESSES, help="default: this shell's")
    f.add_argument("--related", action="append", default=[], help="an earlier feedback id (repeatable)")
    f.add_argument("--reference", action="append", default=[], help="permitted private evidence (repeatable)")
    f.add_argument(
        "--on-behalf-of",
        default="",
        metavar="ID",
        help="the manager or an initiative manager: the agent this is from (its --session, not yours)",
    )
    args = ap.parse_args(argv)
    try:
        h = make_hub(paths.home(called=called), me=os.environ.get("HC_TERMINAL_ID", ""))
        if args.command == "agents":
            print(h.list_agents())
        elif args.command == "read":
            print(h.read_agent(args.id, lines=args.lines, mode=args.mode, turns=args.turns))
        elif args.command == "feedback":
            sys.stdout.write(_feedback(h, args) + "\n")
        else:
            print(h.send(args.to, " ".join(args.text), args.kind, args.title))
        return 0
    except (Refused, OSError, ValueError) as exc:
        print(f"cos hub: {exc}", file=sys.stderr)
        return 1


def _feedback(h: Hub, args: argparse.Namespace) -> str:
    """The hub tool's own handler, run in this process: it works when this session's hub doesn't."""
    session, harness = args.session, args.harness or ""
    if not args.on_behalf_of:  # this shell's own conversation, when the caller didn't say
        own = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
        harness = harness or ("claude-code" if own else "pi" if os.environ.get("COS_HARNESS") == "pi" else "")
        session = session or (own if harness == "claude-code" else "")
    return submit(
        h,
        " ".join(args.text),
        on_behalf_of=args.on_behalf_of,
        harness=harness,
        initiative=args.initiative,
        session=session,
        related=args.related,
        references=args.reference,
    )
