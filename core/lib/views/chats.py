"""One chat tab for each manager: what `cos views --chats` finds, and with --fix, repairs.

The space view's header (core/herdr/space-view) is the one place that opens a manager's chat tab and
pairs it with the agent's tab; it opens one only in a space with none (docs/design/views.md, "One
chat"). Chats that were opened before it did so, two in a space, are taken away here, by their props
(`thread` and `nativeManager`), which only the layout document shows: the extra chat's tab is closed
when it holds no terminal, else the chat pane alone. A terminal is never closed. A space with no chat is
left to the header: --fix asks it to look now (`space-view.sync`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from views.declare import View

PAIR = "space-view.pair."  # shared.json: + the agent's tab id → {tab, pane} of its chat (the header's)
SYNC = "space-view.sync"


@dataclass(frozen=True)
class Chat:
    """One chat pane of a manager's thread, in a tab of its space."""

    tab: str
    name: str  # the tab's
    pane: str
    terminals: int  # terminal panes in its tab
    panes: int  # every pane in its tab


@dataclass
class Space:
    """One view's space: its chats, the one kept, and what --fix does."""

    view: View
    chats: list[Chat] = field(default_factory=list)
    keep: Chat | None = None
    missing: bool = False  # no space by that name in the window

    @property
    def extra(self) -> list[Chat]:
        """The chats besides the one kept."""
        return [c for c in self.chats if c is not self.keep]

    def actions(self) -> list[tuple[str, dict[str, Any]]]:
        """The Herdr commands --fix runs for this space."""
        if self.missing:
            return []
        if not self.chats:
            return [(SYNC, {})]
        return [
            ("tab.close", {"id": c.tab, "confirmed": True}) if not c.terminals else ("pane.close", {"pane": c.pane})
            for c in self.extra
        ]

    def said(self) -> str:
        """One line: all is well, or what --fix would do."""
        where = self.view.space
        if self.missing:
            return f"{where}: no such space in the window"
        if not self.chats:
            return f"{where}: no chat: the space view opens one (--fix asks it now)"
        kept = f"tab {self.keep.name!r} (pane {self.keep.pane})" if self.keep else "?"
        if not self.extra:
            return f"{where}: one chat, {kept}"
        gone = "; ".join(
            f"closes tab {c.name!r} (pane {c.pane}, {c.panes} pane(s), no terminal)"
            if not c.terminals
            else f"closes the chat pane {c.pane} in tab {c.name!r} (it has a terminal, which stays)"
            for c in self.extra
        )
        return f"{where}: {len(self.chats)} chats: keeps {kept}; {gone}"


def _chats(tabs: Sequence[Mapping[str, Any]], blocks: Mapping[str, list[dict[str, Any]]], view: View) -> list[Chat]:
    found = []
    for tab in tabs:
        if tab.get("name") == view.tab:
            continue
        mine = blocks.get(str(tab.get("id")), [])
        terminals = sum(1 for b in mine if b.get("terminal"))
        for b in mine:
            props = b.get("props") or {}
            if b.get("mod") == "chat" and props.get("thread") == view.thread and props.get("nativeManager"):
                found.append(Chat(str(tab["id"]), str(tab.get("name") or ""), str(b["pane"]), terminals, len(mine)))
    return found


def plan(
    spaces: Sequence[Mapping[str, Any]],
    blocks: Mapping[str, list[dict[str, Any]]],
    views: Sequence[View],
    pairs: Mapping[str, Any],
) -> list[Space]:
    """Each view's space with a chat face: its manager's chats in tab order, and the one kept.

    `spaces`: `herdr-app ls`'s; `blocks`: each tab's panes with their props (HerdrUI.panes_by_tab);
    `pairs`: shared.json. The one kept is the one the header paired with the agent's tab, else the first.
    """
    found = []
    for view in views:
        if not view.chat:
            continue
        space = next((s for s in spaces if s.get("name") == view.space), None)
        if space is None:
            found.append(Space(view, missing=True))
            continue
        tabs = space.get("tabs") or []
        chats = _chats(tabs, blocks, view)
        paired = {(pairs.get(PAIR + str(t.get("id"))) or {}).get("pane") for t in tabs if t.get("name") == view.tab}
        keep = next((c for c in chats if c.pane in paired), chats[0] if chats else None)
        found.append(Space(view, chats, keep))
    return found


def pairs(herdr_home: Path) -> Mapping[str, Any]:
    """What the window keeps in shared.json; {} when it can't be read."""
    try:
        told = json.loads((herdr_home / "shared.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return told if isinstance(told, dict) else {}


def repair(found: Sequence[Space], do: Callable[[str, dict[str, Any]], str] | None) -> list[str]:
    """What each space's chats are, and with `do` (--fix), what was done; a dry run without it.

    `do` runs one Herdr command and gives "" or what went wrong; the other spaces go on either way.
    """
    said = []
    for space in found:
        said.append(space.said())
        if do is None:
            continue
        for command, args in space.actions():
            failed = do(command, args)
            said.append(f"  {command} {json.dumps(args)}: {failed or 'done'}")
    return said


def report(found: Sequence[Space], do: Callable[[str, dict[str, Any]], str] | None) -> tuple[list[str], int]:
    """`cos views --chats [--fix]`: what to say, and 1 when a space isn't right and nothing was fixed."""
    said = repair(found, do)
    wrong = any(s.actions() for s in found)
    if wrong and do is None:
        said.append("views: a dry run; --fix does it")
    return said, 1 if wrong and do is None else 0


class Layout(Protocol):
    """A snapshot of the window (herdr.Snapshot): `herdr-app ls`'s spaces."""

    @property
    def spaces(self) -> Sequence[Mapping[str, Any]]:
        """Each space with its tabs."""


class Window(Protocol):
    """What check() reads and runs: the cos CLI's Herdr."""

    def snapshot(self) -> Layout:
        """The window's spaces and tabs."""

    def panes_by_tab(self) -> dict[str, list[dict[str, Any]]]:
        """Each tab's panes with their props."""

    def do(self, command: str, args: dict[str, Any]) -> object:
        """Run one Herdr command."""


def check(
    window: Window, views: Sequence[View], herdr_home: Path, *, fix: bool, error: type[Exception]
) -> tuple[list[str], int]:
    """`cos views --chats [--fix]` on the window: what to say, and its exit code (report)."""
    try:
        found = plan(window.snapshot().spaces, window.panes_by_tab(), views, pairs(herdr_home))
    except error as exc:
        return [f"cos: the window's layout can't be read: {exc}"], 1

    def do(command: str, args: dict[str, Any]) -> str:
        try:
            window.do(command, args)
        except error as exc:
            return str(exc)
        return ""

    return report(found, do if fix else None)
