"""What a thread's agent can run with "/": its harness's commands and its skills (chat/slash.py).

The window asks each time the owner opens the composer's list. Nothing of the conversation is
read: of the session record, only the skill list Claude Code wrote into it.
"""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

import agent_read
import attention
import hub
import instance
import paths
from chat import reply, settings, slash, threads
from herdr import Herdr

NAME = "slash"
HELP = "what a thread's agent can run with /: its harness's commands and its skills"


def arguments(parser: ArgumentParser) -> None:
    """The thread and the output format."""
    parser.add_argument("thread", help="an id from chat.py threads")
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """Report {thread, app, source, commands}; a thread that isn't running has none."""
    attention.check_home(home)
    if not settings.enabled(home):
        raise ValueError("chat is off ([chat] enabled = true in manager.toml turns it on)")
    at = instance.place_for(home)
    thread = threads.resolve(home, threads.directory(home, Herdr(at)), args.thread, at.hub_dir)
    agent = thread.agent
    source = "none"
    listed: list[dict[str, str]] = []
    if agent is not None and agent.app in slash.COMMANDS and agent.cwd.startswith("/"):
        user_home = paths.machine()[1].resolve()
        session = threads.session_of(agent, at.hub_dir)
        record = agent_read.record_path(user_home, agent.app, agent.cwd, session) if session else None
        # Where the harness reads skills: the agent's folder, and the home an initiative manager is
        # started with (--add-dir); the owner's own, which pi reads only with [pi] user_skills.
        folders = [Path(agent.cwd) / ".claude" / "skills"]
        if agent.role == hub.INITIATIVE_MANAGER:
            folders.append(home / ".claude" / "skills")
        pi = instance.load(home).pi
        mine = not (agent.app == "pi" and isinstance(pi, dict) and pi.get("user_skills") is False)
        source, listed = slash.listing(
            agent.app, record, folders, owner_skills=user_home / ".claude" / "skills" if mine else None
        )
    out = {
        "thread": thread.id,
        "app": agent.app if source != "none" and agent else "",
        "source": source,
        "commands": listed,
    }
    reply(args, out, "\n".join(f"{c['name']:<28} {c['about']}" for c in listed))
    return 0
