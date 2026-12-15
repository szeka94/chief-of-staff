"""Dock a thread's chat in its own space: a tab whose only pane is the chat mod, shown for that
thread, beside the agent's own tab (Herdr's `tab.new {mod, props}`). The terminal stays in its tab,
one click away; the chat's Open terminal selects it.

One chat tab per space, found by its name: the manager's space holds the manager's, an initiative's
space its initiative manager's. Docking again finds it, so every start can dock.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from chat import settings, threads
from herdr import Herdr

TAB = "chat"       # the chat tab's name in a thread's space
MOD = "chat"       # the mod's folder under Herdr's mods/ (chat.py install-mod links it by this name)


def thread_of(initiative: str) -> str:
    """The thread an agent's start docks: the manager's ("👑" is how cos names the manager's home), or
    the initiative's."""
    return threads.MANAGER if initiative in ("", "👑") else initiative


def dock(home: Path, herdr: Herdr, thread: str, *, focus: bool = False) -> Optional[str]:
    """Make the thread's chat tab when its space has none, right after the agent's tab; with focus,
    show it. Its tab id; None when chat is off. A ValueError when the thread or its space is not found."""
    if not settings.enabled(home):
        return None
    th = threads.resolve(home, None, thread)
    snap = herdr.snapshot()
    space = snap.space(th.space)
    if space is None:
        raise ValueError(f"{th.title} has no space {th.space!r} yet: start it first")
    tab = next((t for t in space.get("tabs", []) if t.get("name") == TAB), None)
    if tab is None:
        herdr.do("tab.new", {"space": space["id"], "name": TAB, "mod": MOD, "props": {"thread": th.id},
                             "focus": focus})
        space = next((s for s in herdr.snapshot().spaces if s.get("id") == space["id"]), {})
        tab = next((t for t in space.get("tabs", []) if t.get("name") == TAB), None)
        if tab is None:
            raise ValueError(f"the chat tab did not appear in {th.space!r}")
        ids = [t.get("id") for t in space.get("tabs", [])]
        agent = next((t for t in space.get("tabs", []) if th.tab and t.get("name") == th.tab), None)
        if agent is not None:
            want = ids.index(agent["id"]) + 2          # 1-based, right after the agent's tab
            if ids.index(tab["id"]) + 1 != want:
                herdr.do("tab.move", {"id": tab["id"], "index": min(want, len(ids))})
    if focus:
        herdr.do("tab.select", {"id": tab["id"]})
    return str(tab["id"])
