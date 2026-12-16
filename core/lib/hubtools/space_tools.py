"""Register the Herdr tools of a manager's own space.

They show what the space holds, open a file or a mod there, arrange it, close what isn't a terminal,
and take a screenshot while it is on screen.

The scope is the caller's own space (space_mine.py). No tool takes a space: every tab and pane id
given is looked up in that space and refused when it isn't there, every command names its target by
id (never Herdr's default, the focused or selected one), and nothing makes a space. A terminal is
never closed: a tab or pane with one is refused. Showing a tab, or splitting a pane (Herdr may show
the split's space), is refused while another space is on screen, so an agent never takes the screen
from the owner.

Everything opened carries, in its props under BACK, the view it covered: the pane zoomed before an
overlay, the tab shown before a new tab. herdr_close puts that view back. herdr_open is in
space_open.py; with no tab or pane, herdr_close takes away what is on top of the space's view.
"""

from __future__ import annotations

import contextlib
import json
from functools import partial
from pathlib import Path
from typing import Callable

import views
from attention import herdr_home
from herdr import HerdrError

from .base import HubBase, Refused, S, _schema, _specs
from .catalog import ToolSpec
from .space_mine import BACK, CHAT, CHAT_TAB, DOC, Json, Mine, do, free_name, mine, sync
from .space_open import MODS, WHERE, open_view

SHOTS_KEPT = 3600  # seconds a screenshot is kept

RULE = (
    " Only in your own space (the one your terminal is in): ids from another space are refused, "
    "and no tool makes a space."
)


def _pane_view(tab: Json, pane: Json, me: str) -> Json:
    out: Json = {"pane": pane.get("pane")}
    terminal = pane.get("terminal")
    if terminal:
        info: Json = next((t for t in tab.get("terminals") or [] if t.get("terminal") == terminal), {})
        out["kind"] = "agent" if info.get("app") or info.get("status") else "terminal"
        out["terminal"] = terminal
        out.update({key: info[key] for key in ("app", "status") if info.get(key)})
        if terminal == me:
            out["you"] = True
    else:
        out["kind"] = "mod"
        out["mod"] = pane.get("mod")
        props = pane.get("props") or {}
        out.update({("file" if key == "path" else key): props[key] for key in ("path", "thread") if props.get(key)})
    return out


def space(session: HubBase) -> str:
    """The caller's space: each tab, whether it is shown, and what each pane holds."""
    m = mine(session)
    tabs = []
    for tab in m.tabs():
        entry = {"id": tab.get("id"), "name": tab.get("name"), "shown": bool(tab.get("active"))}
        if tab.get("id") == m.tab.get("id"):
            entry["yours"] = True
        entry["panes"] = [_pane_view(tab, p, session.me) for p in m.panes.get(str(tab.get("id")), [])]
        tabs.append(entry)
    name = str(m.space.get("name"))
    out: Json = {"space": name, "on_screen": m.shown, "tabs": tabs}
    if m.has_view():  # its own view (core/lib/views/): what is on top of it, if anything
        on_top = views.overlays(herdr_home()).get(name)
        out["view"] = {"on_top": on_top.get("path") if isinstance(on_top, dict) else None}
    return json.dumps(out, ensure_ascii=False, indent=1)


def _no_terminal(tab: Json, panes: list[Json]) -> str | None:
    """Why the tab can't be closed or renamed by an agent, or None."""
    if tab.get("terminals") or any(p.get("terminal") for p in panes):
        return f"tab {tab.get('id')} holds a terminal: only the owner closes or renames those"
    return None


def _select(session: HubBase, m: Mine, tab: str) -> str:
    target = m.find_tab(tab)
    if not m.shown:
        raise Refused(
            "your space isn't on screen: the owner is looking at another one, and showing "
            "yours would take it from them. Say what to look at instead."
        )
    do(session, "tab.select", {"id": target["id"]})
    return f"tab {target.get('name')!r} shown"


def _rename(session: HubBase, m: Mine, tab: str, name: str) -> str:
    target = m.find_tab(tab)
    why = _no_terminal(target, m.panes.get(str(target.get("id")), []))
    if why:
        raise Refused(why)
    if name == CHAT_TAB:
        raise Refused(f"{CHAT_TAB!r} names the space's docked chat")
    if name:
        free_name(m, name, but=str(target.get("id")))
    do(session, "tab.rename", {"id": target["id"], "name": name})
    return f"tab {tab} renamed {name!r}" if name else f"tab {tab} unnamed"


def arrange(
    session: HubBase, action: str, tab: str | None = None, pane: str | None = None, name: str | None = None
) -> str:
    """Show a tab, zoom a pane, or rename a tab, in the caller's space."""
    m = mine(session)
    if action == "select":
        if not tab or pane or name is not None:
            raise Refused("select takes a tab")
        return _select(session, m, tab)
    if action == "zoom":
        if not pane or tab or name is not None:
            raise Refused("zoom takes a pane")
        _, target = m.find_pane(pane)
        do(session, "pane.zoom", {"pane": target["pane"]})
        return f"pane {pane} zoomed (or back to all panes, if it was)"
    if action == "rename":
        if not tab or pane or name is None:
            raise Refused("rename takes a tab and a name")
        return _rename(session, m, tab, name)
    raise Refused("action is one of select, zoom, rename")


def close(session: HubBase, tab: str | None = None, pane: str | None = None) -> str:
    """Close a mod pane or a tab of mods in the caller's space, never a terminal, never the chat.

    With neither tab nor pane: what is on top of its view.
    """
    if tab and pane:
        raise Refused("give one of tab and pane (neither: what is on top of your view)")
    m = mine(session)
    if pane:
        return _close_pane(session, m, pane)
    if tab:
        return _close_tab(session, m, tab)
    if not views.close(herdr_home(), m.name):
        return "nothing was on top of your space's view"
    sync(session)
    return "closed: your space shows its view again"


def _close_pane(session: HubBase, m: Mine, pane: str) -> str:
    holder, target = m.find_pane(pane)
    if target.get("terminal") or not target.get("mod"):
        raise Refused(f"pane {pane} is a terminal: never closed here")
    if target.get("mod") == CHAT:
        raise Refused("that is the owner's chat with you: they close it themselves")
    tab_id = str(holder.get("id"))
    do(session, "pane.close", {"pane": target["pane"]})
    back = (target.get("props") or {}).get(BACK) or {}
    zoom = back.get("zoom") if isinstance(back, dict) else ""
    still = zoom and any(p.get("pane") == zoom for p in session.herdr.panes(tab_id))
    if still and session.herdr.zoomed(tab_id) != zoom:
        do(session, "pane.zoom", {"pane": zoom})
        return f"pane {pane} ({target.get('mod')}) closed; pane {zoom} shown again as before"
    return f"pane {pane} ({target.get('mod')}) closed"


def _close_tab(session: HubBase, m: Mine, tab: str) -> str:
    target = m.find_tab(tab)
    panes = m.panes.get(str(target.get("id")), [])
    why = _no_terminal(target, panes)
    if why:
        raise Refused(why)
    if any(p.get("mod") == CHAT for p in panes) or target.get("name") == CHAT_TAB:
        raise Refused("that tab holds the owner's chat with you: they close it themselves")
    back = next(((p.get("props") or {}).get(BACK) for p in panes if (p.get("props") or {}).get(BACK)), None) or {}
    before = back.get("tab") if isinstance(back, dict) else None
    do(session, "tab.close", {"id": target["id"], "confirmed": True})
    if before and target.get("active") and m.shown and any(t.get("id") == before for t in m.tabs()):
        do(session, "tab.select", {"id": before})
        return f"tab {target.get('name')!r} closed; the tab it covered is shown again"
    return f"tab {target.get('name')!r} closed"


def shot(session: HubBase) -> str:
    """A PNG of the window, only while the caller's space is the one on screen."""
    if not mine(session).shown:
        raise Refused("your space isn't on screen, and the screenshot is of the whole window: refused")
    folder = session.spool.root / "shots"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    now = session.now()
    for old in folder.glob("*.png"):
        with contextlib.suppress(OSError):
            if now - old.stat().st_mtime > SHOTS_KEPT:
                old.unlink()
    path = folder / f"{session.me}-{int(now * 1000)}.png"
    try:
        made = session.herdr.shot(str(path))
    except HerdrError as exc:
        raise Refused(f"Herdr: {exc}") from None
    if not mine(session).shown:  # the owner moved on while it was taken
        Path(made).unlink(missing_ok=True)
        raise Refused("your space left the screen while the screenshot was taken: refused")
    return f"the window as it is now: {made} (read it as an image; kept an hour)"


OPEN_SCHEMA = _schema(
    {
        "mod": {
            **S,
            "enum": list(MODS),
            "default": DOC,
            "description": "doc: the file viewer (markdown, PDF, image, text); chat: your chat with the owner; "
            "attention: the owner's Attention pane",
        },
        "path": {**S, "description": "the file, for doc"},
        "where": {
            **S,
            "enum": list(WHERE),
            "default": "overlay",
            "description": "overlay: on top of your space's view until closed, then the view is back as it "
            "was (shown when the owner opens your space; a space with no view: over your tab, "
            "only while on screen); here: a split beside you in your tab; new_tab: a new tab "
            "in your space; replace: in place of the same mod's pane in your tab. here and "
            "replace only while your space is on screen",
        },
        "name": {**S, "description": "new_tab: the tab's name (default: the file's name)"},
        "show": {
            "type": "boolean",
            "default": True,
            "description": "new_tab: show it at once; only when your space is on screen",
        },
    },
    [],
)
ID_TAB = {**S, "description": "a tab id from herdr_space"}
ID_PANE = {**S, "description": "a pane id from herdr_space"}
ARRANGE_SCHEMA = _schema(
    {
        "action": {**S, "enum": ["select", "zoom", "rename"]},
        "tab": ID_TAB,
        "pane": ID_PANE,
        "name": {**S, "description": "rename: the new name; empty: back to its number"},
    },
    ["action"],
)
SAID = {
    "herdr_space": "Your Herdr space: its tabs (which is shown, which is yours) and what each pane "
    "holds (an agent, a terminal, or a mod and its file), and whether the space is on screen. "
    "Use it for the ids the other herdr_ tools take.",
    "herdr_open": "Show the owner a file in the doc viewer (markdown, PDF, image, text), or open your "
    "chat or the Attention pane, in your space: beside you in your tab, in a new tab, or in place of "
    "the viewer already in your tab. Use it, not herdr-app or chat.py, when asked to open or show "
    "something here.",
    "herdr_arrange": "In your space: select shows a tab (refused while another space is on screen: "
    "never take the owner's screen), zoom shows one pane over its tab (or all again), rename "
    "names a tab that holds no terminal.",
    "herdr_close": "Close a pane or a tab you opened in your space: mods only; what it covered is shown "
    "again. With neither tab nor pane: what you showed on top of your space's view. A terminal (an "
    "agent's or a shell's) and the owner's chat are never closed here.",
    "herdr_shot": "A screenshot of the Herdr window, to check what you opened looks right; only while "
    "your space is the one on screen, else refused. Returns a PNG path to read.",
}


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """The managers' own-space Herdr tools."""
    if not session.manages:
        return {}
    tools: list[tuple[str, Json, Callable[..., str]]] = [
        ("herdr_space", _schema({}, []), space),
        ("herdr_open", OPEN_SCHEMA, open_view),
        ("herdr_arrange", ARRANGE_SCHEMA, arrange),
        ("herdr_close", _schema({"tab": ID_TAB, "pane": ID_PANE}, []), close),
        ("herdr_shot", _schema({}, []), shot),
    ]
    return _specs((name, SAID[name] + RULE, schema, partial(run, session)) for name, schema, run in tools)
