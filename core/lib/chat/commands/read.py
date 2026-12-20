"""One thread's timeline: its live session's events after a cursor, and its open Attention items.

The conversation is the owner's: without the window's read token (chat/owner.py) a read gives the
thread's state and nothing of what was said or raised in it, so no agent reads through it more than
the hub's own `read_agent` lets it.
"""

from __future__ import annotations

import sys
from argparse import ArgumentParser, Namespace
from functools import partial
from pathlib import Path

import agent_read
import attention
import instance
import paths
from chat import owner, reply, settings, threads, transcript
from chat.timeline import Timeline
from herdr import Herdr

NAME = "read"
HELP = "a thread's events after a cursor and its open items (only with the window's read token)"
LIMIT_MAX = 1000


def arguments(parser: ArgumentParser) -> None:
    """The thread, the cursor, how many events, and the window's read token."""
    parser.add_argument("thread", help="an id from chat.py threads")
    parser.add_argument("--after", default="", help="the cursor a read returned (default: the newest events)")
    parser.add_argument("--limit", type=int, default=200, help=f"at most this many events, 1 to {LIMIT_MAX}")
    parser.add_argument(
        "--read-token-stdin",
        action="store_true",
        help="the window's read token is the first line of stdin (never an argument); without it, the state only",
    )
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def _record(thread: threads.Thread, spool: Path) -> transcript.Record | None:
    """The live agent's own session record, as agent_read finds it; None when there is none."""
    agent = thread.agent
    session = thread.session or (threads.session_of(agent, spool) if agent is not None else "")
    if agent is None or not session:
        return None
    user_home = paths.machine()[1].resolve()
    path = agent_read.record_path(user_home, agent.app, agent.cwd, session)
    return transcript.Record(path, agent.app, agent.cwd, session) if path is not None else None


def run(args: Namespace, home: Path) -> int:
    """Report {thread, session, state, detail, cursor, reset, folder, events, attention}."""
    if not 1 <= args.limit <= LIMIT_MAX:
        raise ValueError(f"--limit is 1 to {LIMIT_MAX}")
    attention.check_home(home)
    if not settings.enabled(home):
        raise ValueError("chat is off ([chat] enabled = true in manager.toml turns it on)")
    at = instance.place_for(home)
    token = owner.stdin_token(sys.stdin) if args.read_token_stdin else ""
    full = owner.may_read(home, at.herdr_home, token)
    thread = threads.resolve(home, threads.directory(home, Herdr(at)), args.thread, at.hub_dir)
    queue = attention.queue_dir(home)
    out: dict[str, object] = {
        "thread": thread.id,
        "session": "",
        # without the token the record isn't looked at: a live agent is only "running"
        "state": "stopped" if thread.agent is None else "no-transcript" if full else "running",
        "detail": "full" if full else "none",
        "cursor": args.after,
        "reset": False,
        "folder": "",
        "events": [],
        "attention": [
            threads.card(i)
            for i in threads.in_time(attention.items(queue) if full else [])
            if "error" not in i and threads.raised_here(thread, i)
        ],
    }
    record = _record(thread, at.hub_dir) if full else None
    if record is not None:
        make = partial(Timeline, record.app, check_item=threads.item_check(queue, thread))
        try:
            found = transcript.read(record, args.after, limit=args.limit, make=make)
        except (OSError, ValueError, TypeError, RuntimeError):
            found = None  # unreadable, or not this session's: no transcript
        if found is not None:
            out.update(
                session=record.session,
                state="running",
                cursor=found.cursor,
                reset=found.reset,
                folder=str(record.path.parent),
                transcript=str(record.path),
                events=found.events,
            )
    events = out["events"]
    text = f"{thread.id}: {out['state']}, {len(events) if isinstance(events, list) else 0} events"
    reply(args, out, text)
    return 0
