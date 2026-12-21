"""Manager and initiative threads, plus conversations bound to individual Herdr agents."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import attention
import harness
import hub
import initiative as ini_lib
from herdr import HerdrError
from hub import Agent, Directory

MANAGER = "manager"
SESSION_THREAD = re.compile(rf"agent:({hub.TERMINAL_ID.pattern}):(claude-code|codex|pi):({hub.UUID.pattern})")
ITEM_TEXT = ("id", "kind", "initiative", "title", "about", "decide", "recommendation", "file", "created", "updated")
ITEM_LISTS = ("options", "questions")


class Thread(NamedTuple):
    """One thread: who it is, where it lives, and its live agent (None when it isn't running)."""

    id: str
    title: str
    role: str
    initiative: str
    space: str
    tab: str
    agent: Agent | None
    session: str = ""


def directory(home: Path, herdr: object) -> Directory:
    """The live agents of this home's place; Herdr's failure is a plain error."""
    try:
        return hub.discover(herdr, home)
    except HerdrError as exc:
        raise ValueError(f"Herdr: {exc}") from None


def threads(home: Path, found: Directory | None, spool: Path | None = None) -> list[Thread]:
    """List the manager and initiative threads, then any live bound agent conversations."""
    inis = hub.initiatives(home)
    out = [
        Thread(
            MANAGER,
            "Manager",
            hub.MANAGER,
            "",
            hub.MANAGER_SPACE,
            hub.MANAGER_TAB,
            found.manager() if found is not None else None,
        )
    ]
    for name in hub.known(home):
        ini = inis.get(name)
        part = ini.parts.get(ini_lib.MANAGER) if ini is not None else None
        out.append(
            Thread(
                name,
                name,
                hub.INITIATIVE_MANAGER,
                name,
                ini.space if ini is not None else name,
                part.tab if part is not None else "",
                found.initiative_manager(name) if found is not None else None,
            )
        )
    if found is not None and spool is not None:
        out.extend(thread for agent in found.agents.values() if (thread := agent_thread(agent, spool)) is not None)
    return out


def is_session(name: object) -> bool:
    """Whether a thread key names one specific agent conversation."""
    return isinstance(name, str) and SESSION_THREAD.fullmatch(name) is not None


def agent_thread(agent: Agent, spool: Path) -> Thread | None:
    """The conversation identified by this terminal's live harness and COS binding."""
    if agent.role in (hub.MANAGER, hub.INITIATIVE_MANAGER) or not harness.is_agent(agent.app):
        return None
    if not hub.TERMINAL_ID.fullmatch(agent.id) or not agent.cwd.startswith("/"):
        return None
    session = session_of(agent, spool)
    if not hub.UUID.fullmatch(session):
        return None
    if agent.app == "claude-code" and hub.read_session(spool, agent.id, hub.CLAUDE_SESSIONS) not in ("", session):
        return None
    title = f"{agent.tab or agent.app} ({agent.id})"
    return Thread(
        f"agent:{agent.id}:{agent.app}:{session}",
        title,
        agent.role,
        agent.initiative,
        agent.space,
        agent.tab,
        agent,
        session,
    )


def resolve(home: Path, found: Directory | None, name: str, spool: Path | None = None) -> Thread:
    """Resolve session keys only while the same conversation is bound to the same terminal."""
    if match := SESSION_THREAD.fullmatch(name):
        agent = found.get(match[1]) if found is not None else None
        thread = agent_thread(agent, spool) if agent is not None and spool is not None else None
        if thread is not None and thread.id == name:
            return thread
        return Thread(name, "Agent session", hub.OTHER, "", "", "", None, match[3])
    for thread in threads(home, found):
        if thread.id == name:
            return thread
    raise ValueError(f"no thread {name[:120]!r}: use an id from chat.py threads")


def session_of(agent: Agent, spool: Path) -> str:
    """The live session's id, as the hub's read_agent takes it: pi's only when its bridge agrees.

    A Claude Code session whose hub server has ended (it crashed, or Claude Code gave up on it) keeps
    running without the hub's labels: its SessionStart hook's record still names its conversation.
    """
    if agent.app == "pi" and agent.session != hub.read_session(spool, agent.id):
        return ""
    if agent.app == "claude-code" and not agent.session:
        return hub.read_session(spool, agent.id, hub.CLAUDE_SESSIONS)
    return agent.session


def raised_here(thread: Thread, item: dict[str, object]) -> bool:
    """An item this thread's agent raised: in its role and scope, or in its live session."""
    if thread.session:
        return bool(thread.agent and item.get("raised_by") == thread.agent.id and item.get("session") == thread.session)
    session = thread.agent.session if thread.agent is not None else ""
    if session and item.get("session") == session:
        return True
    return item.get("role") == thread.role and (
        thread.role == hub.MANAGER or item.get("initiative") == thread.initiative
    )


def card(item: dict[str, object]) -> dict[str, object]:
    """What a decision card shows of an open item (the fields `attention.py show --json` gives)."""
    out: dict[str, object] = {k: str(item.get(k) or "") for k in ITEM_TEXT}
    out.update({k: item[k] if isinstance(item.get(k), list) else [] for k in ITEM_LISTS})
    out["relay"] = bool(item.get("relay"))
    # A permission prompt (relayed from Claude Code, or a pi request) or an item that runs a command
    # when approved: the window reads it with `show` and draws the exact call before any answer.
    out["panel_only"] = bool(item.get("relay") or item.get("policy_request") or item.get("action"))
    return out


def raised_at(item: dict[str, object]) -> str:
    """When an item was raised (its `created`, else its `updated`): the order its card takes."""
    return str(item.get("created") or item.get("updated") or "")


def in_time(items: list[dict[str, object]]) -> list[dict[str, object]]:
    """Items oldest first, as their cards stand in a thread: the newest nearest the composer."""
    return sorted(items, key=lambda i: (raised_at(i), str(i.get("id") or "")))


def item_check(queue: Path, thread: Thread) -> Callable[[str], None]:
    """The `show` tool's Attention rule for this thread's agent, to check a recorded call again."""
    me = thread.agent.id if thread.agent is not None else ""

    def check(item_id: str) -> None:
        try:
            found, _ = attention.find(queue, item_id)
        except OSError as exc:
            raise ValueError(f"the Attention list can't be read: {exc}") from None
        if thread.session and not raised_here(thread, found):
            raise ValueError("the item belongs to another conversation")
        why = attention.may_see(thread.role, thread.initiative, me, found)
        if why:
            raise ValueError(why)

    return check


def listing(thread: Thread, items: list[dict[str, object]], spool: Path) -> dict[str, object]:
    """A thread as `threads --json` gives it; `open` counts the open items raised in its scope."""
    a = thread.agent
    out: dict[str, object] = {
        "id": thread.id,
        "title": thread.title,
        "role": thread.role,
        "initiative": thread.initiative,
        "agent": a.id if a else "",
        "running": a is not None,
        "status": a.status if a else "",
        "space": a.space if a else thread.space,
        "tab": a.tab if a else thread.tab,
        "tab_id": a.tab_id if a else "",  # Herdr's id of the live tab: what tab.select takes
        "app": a.app if a else "",
        "session": session_of(a, spool) if a else "",
        "open": sum(
            1
            for i in items
            if "error" not in i and (raised_here(thread, i) if thread.session else attention.scope_of(i) == thread.id)
        ),
    }
    if thread.session and a is not None:
        out.update(space_id=a.space_id, kind="session")
    return out


def team(found: Directory, spool: Path) -> list[dict[str, str]]:
    """Every agent in the directory, with a chat link or availability for workers."""
    rows = []
    for a in found.agents.values():
        row = {"id": a.id, "role": a.role, "initiative": a.initiative, "tab": a.tab, "status": a.status}
        if a.role not in (hub.MANAGER, hub.INITIATIVE_MANAGER):
            thread = agent_thread(a, spool)
            if thread is not None:
                row["thread"] = thread.id
            else:
                row["chat_unavailable"] = "No session binding" if harness.is_agent(a.app) else "Unsupported or exited"
        rows.append(row)
    return rows
