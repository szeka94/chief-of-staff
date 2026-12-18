"""The hub's messages from the home's bus log, for the chat's traffic rail (the owner's only)."""

from __future__ import annotations

import sqlite3
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

import attention
import instance
import worklog
from chat import owner, reply, settings, traffic

NAME = "traffic"
HELP = "hub messages in the bus log after a sequence number, without their bodies (needs the window's read token)"
LIMIT_MAX = 1000


def arguments(parser: ArgumentParser) -> None:
    """The sequence to read after, how many, and the window's read token."""
    parser.add_argument("--after", type=int, default=0, help="the cursor a read returned (default: the newest)")
    parser.add_argument("--limit", type=int, default=200, help=f"at most this many messages, 1 to {LIMIT_MAX}")
    parser.add_argument(
        "--read-token-stdin",
        action="store_true",
        help="the window's read token is the first line of stdin (never an argument); without it nothing is read",
    )
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def _unavailable(home: Path, token: str) -> str:
    """Why there is no traffic to show, in plain words; "" when there is."""
    if not settings.enabled(home):
        return "chat is off ([chat] enabled = true in manager.toml turns it on)"
    if not owner.may_read(home, instance.place_for(home).herdr_home, token):
        return "only the owner's window sees the traffic: the window's read token is missing or wrong"
    return ""


def run(args: Namespace, home: Path) -> int:
    """Report {available, reason, cursor, messages}."""
    if args.after < 0 or not 1 <= args.limit <= LIMIT_MAX:
        raise ValueError(f"--after is 0 or more and --limit 1 to {LIMIT_MAX}")
    attention.check_home(home)
    reason = _unavailable(home, owner.stdin_token(sys.stdin) if args.read_token_stdin else "")
    work: list[dict[str, str]] = []
    work_error = ""
    if not reason:
        try:
            work = worklog.recent(home, "progress")
        except (OSError, sqlite3.Error, ValueError):
            work_error = "Work history unavailable"
        if not traffic.folder(home).is_dir():
            reason = "this home has no bus log (.signals/bus/log), so there is no traffic to show"
    found: list[traffic.Message] = []
    cursor: int = args.after
    if not reason:
        try:
            found, cursor = traffic.messages(traffic.folder(home), args.after, args.limit)
        except (OSError, EOFError, ValueError) as exc:
            reason = f"the bus log can't be read: {exc}"
    record = {"available": not reason, "reason": reason, "cursor": cursor, "messages": found}
    record.update(work=work, work_error=work_error)
    text = reason or "\n".join(
        f"{m['seq']} {m['at']} {m['from']} -> {m['to']} {m['kind']}: {m['title']}" for m in found
    )
    reply(args, record, text)
    return 0
