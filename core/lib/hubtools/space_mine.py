"""The caller's own Herdr space, for the own-space tools (space_tools.py, space_open.py).

The scope is the space the caller's terminal (HC_TERMINAL_ID) is in, read from Herdr on every call.
Every tab and pane id given is looked up there and refused when it isn't.
"""

from __future__ import annotations

import contextlib
from typing import Any

import views
from attention import herdr_home
from herdr import HerdrError, Snapshot

from .base import HubBase, Refused

Json = dict[str, Any]

DOC, CHAT, ATTENTION = "doc", "chat", "attention"  # mods in core/herdr/, linked by their name
BACK = "cos_back"  # in an opened item's props: the view it covered
CHAT_TAB = "chat"  # chat/dock.py finds a space's chat tab by this name


class Mine:
    """The caller's space, read once: its tabs, which one holds the caller, each tab's panes."""

    def __init__(self, snap: Snapshot, space: Json, tab: Json, panes: dict[str, list[Json]]) -> None:
        self.snap, self.space, self.tab, self.panes = snap, space, tab, panes

    @property
    def shown(self) -> bool:
        """The owner's window shows this space."""
        return bool(self.space.get("active"))

    @property
    def name(self) -> str:
        """The space's name."""
        return str(self.space.get("name"))

    def tabs(self) -> list[Json]:
        """The space's tabs, in order."""
        return list(self.space.get("tabs") or [])

    def find_tab(self, key: str) -> Json:
        """The tab with this id; Refused when the space has none."""
        tab = next((t for t in self.tabs() if key and t.get("id") == key), None)
        if tab is None:
            raise Refused(f"no tab {key!r} in your space ({self.name}): see herdr_space")
        return tab

    def find_pane(self, key: str) -> tuple[Json, Json]:
        """(its tab, the pane) for this pane id; Refused when the space has none."""
        for tab in self.tabs():
            pane = next((p for p in self.panes.get(str(tab.get("id")), []) if key and p.get("pane") == key), None)
            if pane is not None:
                return tab, pane
        raise Refused(f"no pane {key!r} in your space ({self.name}): see herdr_space")

    def has_view(self) -> bool:
        """The window's layout holds a view for this space (core/lib/views/)."""
        return self.name in views.shown_spaces(herdr_home())


def _holds(terminal: Json, me: str) -> bool:
    if terminal.get("terminal") == me:
        return True
    subs = terminal.get("sub_agents") or []
    return any((s if isinstance(s, str) else (s or {}).get("terminal") or (s or {}).get("address")) == me for s in subs)


def mine(session: HubBase) -> Mine:
    """The caller's own space, from its terminal; Refused when it can't be told."""
    if not session.me:
        raise Refused("this isn't a Herdr terminal (no HC_TERMINAL_ID): the hub can't tell which space is yours")
    if not session.herdr.available():
        raise Refused("herdr-app and hc aren't on PATH: these tools work in the Herdr GUI")
    try:
        snap = session.herdr.snapshot()
        for space in snap.spaces:
            for tab in space.get("tabs") or []:
                if any(_holds(t, session.me) for t in tab.get("terminals") or []):
                    panes = {str(t.get("id")): session.herdr.panes(str(t.get("id"))) for t in space.get("tabs") or []}
                    return Mine(snap, space, tab, panes)
    except HerdrError as exc:
        raise Refused(f"Herdr: {exc}") from None
    raise Refused(f"your terminal {session.me} isn't in any space of this window")


def do(session: HubBase, command: str, args: Json) -> Json:
    """Run a Herdr command; Refused with Herdr's own words when it fails."""
    try:
        out: Json = session.herdr.do(command, args)
    except HerdrError as exc:
        raise Refused(f"Herdr: {exc}") from None
    return out


def sync(session: HubBase) -> None:
    """Tell the view's header; it also reads the overlays file every few seconds, and when it starts."""
    with contextlib.suppress(HerdrError):
        session.herdr.do(f"{views.MOD}.sync", {})


def free_name(m: Mine, name: str, but: str = "") -> None:
    """Refused when another tab of the space has this name."""
    if any(t.get("name") == name and t.get("id") != but for t in m.tabs()):
        raise Refused(f"your space already has a tab named {name!r}")
