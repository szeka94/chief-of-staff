"""Dock a thread's chat in its own space: a tab whose only pane is the chat mod, shown for that
thread, beside the agent's own tab (Herdr's `tab.new {mod, props}`). The terminal stays in its tab,
one click away; the chat's Open terminal selects it.

The manager and initiative managers keep the tab named chat in their space. Worker and ad hoc
conversations have individual tabs matched by the pinned conversation in the layout.

Starts don't dock: they build the views (core/lib/views/), which hold each space's chat. Docking is
by hand (`chat.py dock`), and `undock` takes away what an earlier release docked, the chat tab and a
chat pane in the agent's own tab (docked as a pane, zoomed over its terminal), so the terminal face
shows the terminal.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import instance
from chat import settings, threads
from herdr import Herdr, Snapshot

TAB = "chat"  # the chat tab's name in a thread's space
MOD = "chat"  # the mod's folder under Herdr's mods/ (chat.py install-mod links it by this name)


def _session_panes(herdr: Herdr, snap: Snapshot, thread: str) -> Iterator[tuple[dict, dict, list[dict]]]:
    """Match the pinned conversation in the layout, even if its terminal moved or exited."""
    layout = herdr.panes_by_tab()
    for space in snap.spaces:
        for tab in space.get("tabs", []):
            panes = layout.get(tab["id"], [])
            for pane in panes:
                if pane.get("mod") == MOD and pane.get("props", {}).get("thread") == thread:
                    yield tab, pane, panes


def _dock_session(home: Path, herdr: Herdr, thread: str, *, focus: bool) -> str:
    at = instance.place_for(home)
    th = threads.resolve(home, threads.directory(home, herdr), thread, at.hub_dir)
    if th.agent is None:
        raise ValueError("this agent session is no longer attached to its terminal")
    snap = herdr.snapshot()
    space = next((s for s in snap.spaces if s.get("id") == th.agent.space_id), None)
    if space is None:
        raise ValueError("the agent's space is no longer open")
    existing = next(_session_panes(herdr, snap, thread), None)
    if existing is None:
        name = f"Chat · {th.title}"
        taken = {t["name"] for t in space["tabs"]}
        while name in taken:
            name += " ·"
        herdr.do(
            "tab.new",
            {
                "space": space["id"],
                "name": name,
                "mod": MOD,
                "props": {"thread": thread, "dockTab": name, "dockSpace": space["id"]},
                "focus": False,
            },
        )
        existing = next(_session_panes(herdr, herdr.snapshot(), thread), None)
        if existing is None:
            raise ValueError("the agent session's chat tab did not appear")
        tab = existing[0]
        if th.agent.tab_id in (ids := [t["id"] for t in space["tabs"]]):
            herdr.do("tab.move", {"id": tab["id"], "index": ids.index(th.agent.tab_id) + 2})
    tab_id = str(existing[0]["id"])
    if focus:
        herdr.do("tab.select", {"id": tab_id})
    return tab_id


def dock(home: Path, herdr: Herdr, thread: str, *, focus: bool = False) -> str | None:
    """Make the thread's chat tab when its space has none, right after the agent's tab.

    With focus, show it. The tab id; None when chat is off. A ValueError when the thread or its space
    is not found.
    """
    if not settings.enabled(home):
        return None
    if threads.is_session(thread):
        return _dock_session(home, herdr, thread, focus=focus)
    th = threads.resolve(home, None, thread)
    snap = herdr.snapshot()
    space = snap.space(th.space)
    if space is None:
        raise ValueError(f"{th.title} has no space {th.space!r} yet: start it first")
    tab = next((t for t in space.get("tabs", []) if t.get("name") == TAB), None)
    if tab is None:
        herdr.do("tab.new", {"space": space["id"], "name": TAB, "mod": MOD, "props": {"thread": th.id}, "focus": focus})
        space = next((s for s in herdr.snapshot().spaces if s.get("id") == space["id"]), {})
        tab = next((t for t in space.get("tabs", []) if t.get("name") == TAB), None)
        if tab is None:
            raise ValueError(f"the chat tab did not appear in {th.space!r}")
        ids = [t.get("id") for t in space.get("tabs", [])]
        agent = next((t for t in space.get("tabs", []) if th.tab and t.get("name") == th.tab), None)
        if agent is not None:
            want = ids.index(agent["id"]) + 2  # 1-based, right after the agent's tab
            if ids.index(tab["id"]) + 1 != want:
                herdr.do("tab.move", {"id": tab["id"], "index": min(want, len(ids))})
    if focus:
        herdr.do("tab.select", {"id": tab["id"]})
    return str(tab["id"])


def undock(home: Path, herdr: Herdr, thread: str) -> list[str]:
    """Take away the thread's docked chat; what was closed.

    Its chat tab (named `chat`, no terminal, only chat panes) and any chat pane beside a terminal in
    its space. Terminals are never touched.
    """
    if threads.is_session(thread):
        closed = []
        for tab, pane, panes in list(_session_panes(herdr, herdr.snapshot(), thread)):
            if not tab.get("terminals") and len(panes) == 1:
                herdr.do("tab.close", {"id": tab["id"]})
                closed.append(f"closed chat tab {tab.get('name')!r}")
            else:
                herdr.do("pane.close", {"pane": pane["pane"]})
                closed.append(f"closed chat pane in {tab.get('name')!r}")
        return closed
    th = threads.resolve(home, None, thread)
    space = herdr.snapshot().space(th.space)
    if space is None:
        return []
    said = []
    for tab in space.get("tabs", []):
        panes = herdr.panes(str(tab.get("id")))
        chats = [
            p for p in panes if p.get("mod") == MOD and not threads.is_session(p.get("props", {}).get("thread", ""))
        ]
        if not chats:
            continue
        if not tab.get("terminals") and len(chats) == len(panes):
            herdr.do("tab.close", {"id": tab["id"]})
            said.append(f"closed {th.space}'s chat tab {tab.get('name')!r}")
            continue
        for pane in chats:
            herdr.do("pane.close", {"pane": pane["pane"]})
            said.append(f"closed the chat pane in {th.space}'s tab {tab.get('name')!r}")
    return said


VIEWER = "doc"  # the file viewer mod (core/herdr/doc), split beside a chat


def view(home: Path, herdr: Herdr, thread: str, path: str, *, focus: bool = False) -> dict:
    """Open `path` in the file viewer beside the thread's chat, as its View button does.

    A split to the right of the chat's own pane, replacing the viewer already in that tab. The chat
    tab is looked in first, then the space's other tabs. With focus, its tab is shown. {"tab",
    "pane", "path"}; a ValueError when the thread, its space or a chat in it is not found.
    """
    chat: dict | None
    if threads.is_session(thread):
        match = next(_session_panes(herdr, herdr.snapshot(), thread), None)
        if match is None:
            raise ValueError("open the agent session's chat first")
        tab, chat, panes = match
    else:
        th = threads.resolve(home, None, thread)
        space = herdr.snapshot().space(th.space)
        if space is None:
            raise ValueError(f"{th.title} has no space {th.space!r} yet: start it first")
        for tab in sorted(space.get("tabs", []), key=lambda t: t.get("name") != TAB):
            panes = herdr.panes(str(tab.get("id")))
            ordinary = (p for p in panes if p.get("mod") == MOD and not threads.is_session(p["props"].get("thread")))
            chat = next(ordinary, None)
            if chat is not None:
                break
        else:
            raise ValueError(f"{th.title} has no chat open in {th.space!r}: dock it first (chat.py dock {th.id})")
    for pane in panes:
        if pane.get("mod") == VIEWER:
            herdr.do("pane.close", {"pane": pane["pane"]})
    herdr.do("pane.split", {"direction": "right", "mod": VIEWER, "props": {"path": path}, "pane": chat["pane"]})
    if focus:
        herdr.do("tab.select", {"id": tab["id"]})
    return {"tab": str(tab["id"]), "pane": str(chat["pane"]), "path": path}
