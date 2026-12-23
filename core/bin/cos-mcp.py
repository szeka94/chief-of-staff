#!/usr/bin/env python3
"""Run the hub's MCP server or its shell commands."""

from __future__ import annotations

import argparse
import os
import signal
import sys
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import agent_read
import attention
import code_stamp
import harness as harness_lib
import hub
import initiative as ini_lib
import instance
import paths
import policy
import watch
from herdr import Herdr
from hub import MANAGER
from hubtools import Hub, Refused, Server, shell
from hubtools.base import COS_PATH, load_cos_cli
from hubtools.relay import PERMISSION_REQUEST
from hubtools.server import serve_session

__all__ = [
    "MANAGER", "PERMISSION_REQUEST", "Herdr", "Hub", "Refused", "Server", "agent_read", "attention", "cli", "cos_cli",
    "harness_lib", "hub", "ini_lib", "instance", "main", "policy", "signal", "watch",
]

cos_cli = load_cos_cli(COS_PATH)
_DEFAULT_HERDR = Herdr


def cli(argv: list[str]) -> int:
    """Run a shell command using the home this entry was called through."""
    # Keep the default constructor call, but honor a factory supplied through this entry.
    make_hub = Hub if Herdr is _DEFAULT_HERDR else partial(Hub, Herdr=Herdr)
    return shell.cli(argv, __file__, make_hub)


def _session(args: argparse.Namespace, me: str) -> Hub:
    """The session's hub, only when the agent that opened it reads the same message folder."""
    h: Hub = Hub.session(
        paths.home(explicit=Path(args.home).expanduser()).resolve(),
        args.agent,
        me=me,
        channel=args.channel,
        opened_by=args.opened_by,
        initiative=args.initiative if args.agent else "",
    )
    if args.hub_dir and Path(args.hub_dir) != h.spool.root:
        raise ValueError(
            f"this hub's message folder is {h.spool.root}, and the one that opened it reads {args.hub_dir}: "
            "a message would reach nobody. Its environment (XDG_RUNTIME_DIR, COS_HUB_DIR) is not the opener's"
        )
    return h


def main(argv: list[str] | None = None) -> int:
    """Run the hub on stdio or dispatch a shell command."""
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("send", "agents", "read", "feedback"):
        return cli(argv)
    ap = argparse.ArgumentParser(
        prog="cos-mcp.py",
        description="The hub's MCP server: every agent's way to message the others, and the managers' way to start\n"
        "and stop initiatives and open, read and close agents.",
        usage="%(prog)s --home <home> [--channel] [--agent [--opened-by <id>]]\n"
        "       %(prog)s send <to> <text> [--kind K --title T]\n"
        "       %(prog)s agents\n"
        "       %(prog)s read <id> [--mode clean|transcript|raw]\n"
        "       %(prog)s feedback <text> [--session S --initiative I --on-behalf-of ID]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="from a shell, without the hub's tools (a ticket agent):\n"
        '  send <to> <text>   message an agent: an id from `agents`, "manager", or an initiative\'s\n'
        "                     name (send --help for --kind and --title)\n"
        "  agents             who you may message\n"
        "  read <id>          what a live agent is doing (read --help for the modes)\n"
        "  feedback <text>    file feedback for Doctor when the hub's tools fail (feedback --help)",
    )
    ap.add_argument("--home", required=True, help="the manager's home, or an initiative manager's initiatives/<i>/")
    ap.add_argument("--channel", action="store_true", help="the session listens on the channel")
    ap.add_argument("--agent", action="store_true", help="an agent opened through the hub")
    ap.add_argument("--opened-by", default="", help="the id of the agent that opened it")
    ap.add_argument("--hub-dir", default="", help="the message folder of the hub that opened it")
    ap.add_argument(
        "--initiative",
        default="",
        help="an agent's initiative, when its place doesn't say it (an Attention assistant, in the owner's tab)",
    )
    args = ap.parse_args(argv)
    me = os.environ.get("HC_TERMINAL_ID", "")
    try:
        h = _session(args, me)
    except (OSError, ValueError) as exc:
        print(f"cos-mcp: {exc}", file=sys.stderr)
        return 1
    code_stamp.guard(h.code, h.updated_fix())  # nothing new from a checkout updated under this hub
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # Claude Code ending us: unregister first
    return serve_session(h, me, Server)


if __name__ == "__main__":
    sys.exit(main())
