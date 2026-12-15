"""Provide the hub’s shell commands."""

from __future__ import annotations

import argparse
import os
import sys
from typing import TYPE_CHECKING, Callable

import agent_read
import paths

from .base import Refused

if TYPE_CHECKING:
    from .server import Hub


def cli(argv: list[str], called: str, make_hub: Callable[..., Hub]) -> int:
    """`send` and `agents`, for an agent in Herdr that has a shell but not the hub's tools."""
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
    args = ap.parse_args(argv)
    try:
        h = make_hub(paths.home(called=called), me=os.environ.get("HC_TERMINAL_ID", ""))
        if args.command == "agents":
            print(h.list_agents())
        elif args.command == "read":
            print(h.read_agent(args.id, lines=args.lines, mode=args.mode, turns=args.turns))
        else:
            print(h.send(args.to, " ".join(args.text), args.kind, args.title))
        return 0
    except (Refused, OSError, ValueError) as exc:
        print(f"cos hub: {exc}", file=sys.stderr)
        return 1
