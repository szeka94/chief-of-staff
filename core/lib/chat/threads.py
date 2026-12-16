"""The chat's threads: the manager and each initiative manager of one home, running or not.

A thread id is "manager" or the name of an initiative the hub knows (`hub.known`). It resolves only
through this home's hub directory, read from this home's place (`instance.place_for`): the manager,
or that initiative's initiative manager. Never a worker, another initiative's agent, or a terminal
a caller names.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import attention
import hub
import initiative as ini_lib
from herdr import HerdrError
from hub import Agent, Directory

MANAGER = "manager"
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


def directory(home: Path, herdr: object) -> Directory:
    """The live agents of this home's place; Herdr's failure is a plain error."""
    try:
        return hub.discover(herdr, home)
    except HerdrError as exc:
        raise ValueError(f"Herdr: {exc}") from None


def threads(home: Path, found: Directory | None) -> list[Thread]:
    """The manager's thread, then one per initiative the hub knows, in name order. Without a
    directory, where each thread lives and no agent."""
    inis = hub.initiatives(home)
    out = [Thread(MANAGER, "Manager", hub.MANAGER, "", hub.MANAGER_SPACE, hub.MANAGER_TAB,
                  found.manager() if found is not None else None)]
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
    return out


def resolve(home: Path, found: Directory | None, name: str) -> Thread:
    """The thread `id` names; a ValueError for any other id."""
    for thread in threads(home, found):
        if thread.id == name:
            return thread
    raise ValueError(f"no thread {name!r}: a thread is the manager or one of this home's initiatives")


def session_of(agent: Agent, spool: Path) -> str:
    """The live session's id, as the hub's read_agent takes it: pi's only when its bridge agrees."""
    if agent.app == "pi" and agent.session != hub.read_session(spool, agent.id):
        return ""
    return agent.session


def raised_here(thread: Thread, item: dict[str, object]) -> bool:
    """An item this thread's agent raised: in its role and scope, or in its live session."""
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
    # when approved is answered only in the Attention panel, where the call is shown.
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
        why = attention.may_see(thread.role, thread.initiative, me, found)
        if why:
            raise ValueError(why)

    return check


def listing(thread: Thread, items: list[dict[str, object]], spool: Path) -> dict[str, object]:
    """A thread as `threads --json` gives it; `open` counts the open items raised in its scope."""
    a = thread.agent
    return {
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
        "open": sum(1 for i in items if "error" not in i and attention.scope_of(i) == thread.id),
    }


def team(found: Directory) -> list[dict[str, str]]:
    """Every agent in the directory, for the window's team rail."""
    return [
        {"id": a.id, "role": a.role, "initiative": a.initiative, "tab": a.tab, "status": a.status}
        for a in found.agents.values()
    ]
