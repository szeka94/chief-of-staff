"""Dock a thread's chat in its own space: a tab whose only pane is the chat mod, shown for that
thread, beside the agent's own tab (Herdr's `tab.new {mod, props}`). The terminal stays in its tab,
one click away; the chat's Open terminal selects it.

One chat tab per space, found by its name: the manager's space holds the manager's, an initiative's
space its initiative manager's. Docking again finds it, so every start can dock.

With `[chat] dock = "pane"` the chat goes in the agent's own tab instead: a chat pane split beside
its terminal and zoomed over it, so the space shows one tab for the agent and what shows is the
chat. The terminal keeps running under it; the chat's terminal button and the chat-toggle mod zoom
the terminal pane to show it, and back. A space's old chat tab (a tab named `chat` with no
terminal) is closed once the pane is there. A restart makes a new agent tab: its start docks again.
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


def dock(home: Path, herdr: Herdr, thread: str, *, focus: bool = False, mode: Optional[str] = None) -> Optional[str]:
    """Make the thread's chat tab when its space has none, right after the agent's tab (or, docked as
    a pane, the chat pane in the agent's tab); with focus, show it. The tab id; None when chat is off.
    A ValueError when the thread or its space is not found."""
    if not settings.enabled(home):
        return None
    mode = mode or settings.dock_mode(home)
    if mode not in settings.DOCKS:
        raise ValueError(f"no dock {mode!r}: {', '.join(settings.DOCKS)}")
    th = threads.resolve(home, None, thread)
    snap = herdr.snapshot()
    space = snap.space(th.space)
    if space is None:
        raise ValueError(f"{th.title} has no space {th.space!r} yet: start it first")
    if mode == "pane":
        return _dock_pane(herdr, threads.resolve(home, threads.directory(home, herdr), thread), space, focus)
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


def _dock_pane(herdr: Herdr, th: threads.Thread, space: dict, focus: bool) -> str:
    """The chat as a pane in the agent's own tab, zoomed over the terminal; the old chat tab goes."""
    tabs = space.get("tabs", [])
    want = th.agent.tab_id if th.agent is not None else ""
    agent = next((t for t in tabs if want and t.get("id") == want), None)
    if agent is None or not agent.get("terminals"):
        raise ValueError(f"{th.title} isn't running in {th.space!r}: no tab to dock its chat in")
    panes = herdr.panes(agent["id"])
    if not any(p.get("mod") == MOD for p in panes):
        address = th.agent.id
        terminal = next((p["pane"] for p in panes if p.get("terminal") == address), None) \
            or next((t.get("pane") for t in agent["terminals"] if t.get("terminal") == address), None) \
            or agent["terminals"][0].get("pane")
        made = herdr.do("pane.split", {"direction": "right", "pane": terminal, "mod": MOD, "props": {"thread": th.id}})
        if not made.get("pane"):
            raise ValueError(f"the chat pane did not appear in {th.space!r}")
        herdr.do("pane.zoom", {"pane": made["pane"]})
    for tab in tabs:
        if tab.get("name") == TAB and tab.get("id") != agent["id"] and not tab.get("terminals"):
            if all(p.get("mod") == MOD for p in herdr.panes(tab["id"])):
                herdr.do("tab.close", {"id": tab["id"]})
    if focus:
        herdr.do("tab.select", {"id": agent["id"]})
    return str(agent["id"])


VIEWER = "doc"     # the file viewer mod (core/herdr/doc), split beside a chat


def view(home: Path, herdr: Herdr, thread: str, path: str, *, focus: bool = False) -> dict:
    """Open `path` in the file viewer beside the thread's chat, as its View button does: a split to the
    right of the chat's own pane, replacing the viewer already in that tab. The chat tab is looked in
    first, then the space's other tabs. With focus, its tab is shown. {"tab", "pane", "path"}; a
    ValueError when the thread, its space or a chat in it is not found."""
    th = threads.resolve(home, None, thread)
    space = herdr.snapshot().space(th.space)
    if space is None:
        raise ValueError(f"{th.title} has no space {th.space!r} yet: start it first")
    for tab in sorted(space.get("tabs", []), key=lambda t: t.get("name") != TAB):
        panes = herdr.panes(str(tab.get("id")))
        chat = next((p for p in panes if p.get("mod") == MOD), None)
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
