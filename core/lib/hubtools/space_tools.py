"""Register the Herdr tools of a manager's own space: what it shows, open a file or a mod there,
arrange it, close what isn't a terminal, and a screenshot while it is on screen.

The scope is the caller's own space, the one its terminal (HC_TERMINAL_ID) is in, read from Herdr
on every call. No tool takes a space: every tab and pane id given is looked up in that space and
refused when it isn't there, every command names its target by id (never Herdr's default, the
focused or selected one), and nothing makes a space. A terminal is never closed: a tab or pane
with one is refused. Showing a tab, or splitting a pane (Herdr may show the split's space), is
refused while another space is on screen, so an agent never takes the screen from the owner.

Everything opened carries, in its props under BACK, the view it covered: the pane zoomed before an
overlay, the tab shown before a new tab. herdr_close puts that view back. This is the shape of the
coming base/overlay model (each space's own base panes under a stack of what agents show):
`overlay` is a split zoomed over the tab today and becomes the overlay child of the space's stack
later, and the default once it does.
"""

from __future__ import annotations

import json
import os
import time
from functools import partial
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import policy
from chat import settings
from herdr import HerdrError, Snapshot
from hub import MANAGER

from .base import HubBase, Refused, S, _schema, _specs
from .catalog import ToolSpec

DOC, CHAT, ATTENTION = "doc", "chat", "attention"   # mods in core/herdr/, linked by their name
MODS = (DOC, CHAT, ATTENTION)
WHERE = ("here", "overlay", "new_tab", "replace")
BACK = "cos_back"                                   # in an opened item's props: the view it covered
CHAT_TAB = "chat"                                    # chat/dock.py finds a space's chat tab by this name
SHOTS_KEPT = 3600                                    # seconds a screenshot is kept

RULE = (" Only in your own space (the one your terminal is in): ids from another space are refused, "
        "and no tool makes a space.")


class Mine:
    """The caller's space, read once: its tabs, which one holds the caller, each tab's panes."""

    def __init__(self, snap: Snapshot, space: dict, tab: dict, panes: Dict[str, List[dict]]) -> None:
        self.snap, self.space, self.tab, self.panes = snap, space, tab, panes

    @property
    def shown(self) -> bool:
        """The owner's window shows this space."""
        return bool(self.space.get("active"))

    def tabs(self) -> List[dict]:
        return list(self.space.get("tabs") or [])

    def find_tab(self, id: str) -> dict:
        tab = next((t for t in self.tabs() if id and t.get("id") == id), None)
        if tab is None:
            raise Refused(f"no tab {id!r} in your space ({self.space.get('name')}): see herdr_space")
        return tab

    def find_pane(self, id: str) -> Tuple[dict, dict]:
        for tab in self.tabs():
            pane = next((p for p in self.panes.get(str(tab.get("id")), []) if id and p.get("pane") == id), None)
            if pane is not None:
                return tab, pane
        raise Refused(f"no pane {id!r} in your space ({self.space.get('name')}): see herdr_space")


def _holds(terminal: dict, me: str) -> bool:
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


def _do(session: HubBase, command: str, args: dict) -> dict:
    try:
        return session.herdr.do(command, args)
    except HerdrError as exc:
        raise Refused(f"Herdr: {exc}") from None


def _pane_view(m: Mine, tab: dict, pane: dict, me: str) -> dict:
    out: dict = {"pane": pane.get("pane")}
    terminal = pane.get("terminal")
    if terminal:
        info = next((t for t in tab.get("terminals") or [] if t.get("terminal") == terminal), {})
        out["kind"] = "agent" if info.get("app") or info.get("status") else "terminal"
        out["terminal"] = terminal
        for key in ("app", "status"):
            if info.get(key):
                out[key] = info[key]
        if terminal == me:
            out["you"] = True
    else:
        out["kind"] = "mod"
        out["mod"] = pane.get("mod")
        props = pane.get("props") or {}
        for key in ("path", "thread"):
            if props.get(key):
                out["file" if key == "path" else key] = props[key]
    return out


def space(session: HubBase) -> str:
    """The caller's space: each tab, whether it is shown, and what each pane holds."""
    m = mine(session)
    tabs = []
    for tab in m.tabs():
        entry = {"id": tab.get("id"), "name": tab.get("name"), "shown": bool(tab.get("active"))}
        if tab.get("id") == m.tab.get("id"):
            entry["yours"] = True
        entry["panes"] = [_pane_view(m, tab, p, session.me) for p in m.panes.get(str(tab.get("id")), [])]
        tabs.append(entry)
    return json.dumps({"space": m.space.get("name"), "on_screen": m.shown, "tabs": tabs}, ensure_ascii=False, indent=1)


def _own_thread(session: HubBase) -> str:
    return "manager" if session.role == MANAGER else session.inst.initiative


def _props(session: HubBase, mod: str, path: Optional[str]) -> Tuple[dict, str]:
    """The mod's props and what to call it in the answer."""
    if mod == DOC:
        if not path:
            raise Refused("the doc viewer needs a path")
        file = Path(path).expanduser()
        if not file.is_absolute():
            file = Path(os.getcwd()) / file
        file = file.resolve()
        if any(secret in file.parts for secret in policy.OWNER_SECRETS):
            raise Refused("that file is the owner's secret: it is never shown")
        if not file.is_file():
            raise Refused(f"no file at {file}")
        return {"path": str(file)}, str(file)
    if path:
        raise Refused(f"path is for the doc viewer, not {mod}")
    if mod == CHAT:
        try:
            on = settings.enabled(session.manager_home)
        except (OSError, ValueError) as exc:
            raise Refused(f"chat setting: {exc}") from None
        if not on:
            raise Refused("chat is off in this home ([chat] enabled)")
        return {"thread": _own_thread(session)}, "your chat"
    return {"opened": int(time.time() * 1000)}, "the Attention pane"


def _free_name(m: Mine, name: str, but: str = "") -> None:
    if any(t.get("name") == name and t.get("id") != but for t in m.tabs()):
        raise Refused(f"your space already has a tab named {name!r}")


def open_view(session: HubBase, mod: str = DOC, path: Optional[str] = None, where: str = "here",
              name: Optional[str] = None, show: bool = True) -> str:
    """Open a file in the doc viewer, or a mod, in the caller's space."""
    if mod not in MODS:
        raise Refused(f"no mod {mod!r} here: {', '.join(MODS)}")
    if where not in WHERE:
        raise Refused(f"where is one of {', '.join(WHERE)}")
    props, what = _props(session, mod, path)
    m = mine(session)
    if where == "new_tab":
        if mod == ATTENTION:
            raise Refused("the Attention pane is never a tab of its own: use here")
        title = name or (Path(props["path"]).name if mod == DOC else CHAT_TAB)
        _free_name(m, title)
        focus = bool(show and m.shown)
        shown = next((t.get("id") for t in m.tabs() if t.get("active")), None)
        if focus and shown:
            props[BACK] = {"tab": shown}
        made = _do(session, "tab.new", {"space": m.space["id"], "name": title, "mod": mod, "props": props,
                                        "focus": focus})
        tab_id = made.get("tab") or made.get("id") or _new_tab(session, m, title)
        seen = "shown" if focus else "not shown" + ("" if m.shown else " (your space isn't on screen)")
        return f"opened {what} in a new tab {title!r} (tab {tab_id}), {seen}"
    if name:
        raise Refused("name is for new_tab")
    if not m.shown:
        raise Refused("your space isn't on screen, and a split could show it: use where new_tab "
                      "(it opens without switching)")
    tab_id = str(m.tab.get("id"))
    panes = m.panes.get(tab_id, [])
    same = [p for p in panes if p.get("mod") == mod]
    if mod in (CHAT, ATTENTION) and same:
        raise Refused(f"{what} is open in your tab already (pane {same[0].get('pane')})")
    if where == "overlay":
        props[BACK] = {"zoom": session.herdr.zoomed(tab_id)}
    if where == "replace":
        for pane in same:
            back = (pane.get("props") or {}).get(BACK)
            if back:          # the one replaced covered a view: the new one goes back to it
                props[BACK] = back
            _do(session, "pane.close", {"pane": pane["pane"]})
    anchor = next((p for p in panes if p.get("mod") == CHAT), None) \
        or next((p for p in panes if p.get("terminal") == session.me), None) \
        or next((p for p in panes if p.get("terminal")), None)
    if anchor is None:
        raise Refused("no pane of yours to open it beside")
    made = _do(session, "pane.split", {"direction": "right", "pane": anchor["pane"], "mod": mod, "props": props})
    pane = made.get("pane") or "?"
    if where == "overlay" and made.get("pane"):
        _do(session, "pane.zoom", {"pane": made["pane"]})
        return f"opened {what} over your tab (pane {pane}); herdr_close on it brings back what it covered"
    replaced = f", replacing {len(same)}" if where == "replace" and same else ""
    return f"opened {what} beside you in your tab (pane {pane}{replaced})"


def _new_tab(session: HubBase, m: Mine, name: str) -> str:
    before = {t.get("id") for t in m.tabs()}
    try:
        after = next((s for s in session.herdr.snapshot().spaces if s.get("id") == m.space["id"]), {})
    except HerdrError:
        return "?"
    return next((str(t.get("id")) for t in after.get("tabs") or [] if t.get("id") not in before
                 and t.get("name") == name), "?")


def _no_terminal(tab: dict, panes: List[dict]) -> Optional[str]:
    """Why the tab can't be closed or renamed by an agent, or None."""
    if tab.get("terminals") or any(p.get("terminal") for p in panes):
        return f"tab {tab.get('id')} holds a terminal: only the owner closes or renames those"
    return None


def arrange(session: HubBase, action: str, tab: Optional[str] = None, pane: Optional[str] = None,
            name: Optional[str] = None) -> str:
    """Show a tab, zoom a pane, or rename a tab, in the caller's space."""
    m = mine(session)
    if action == "select":
        if not tab or pane or name is not None:
            raise Refused("select takes a tab")
        target = m.find_tab(tab)
        if not m.shown:
            raise Refused("your space isn't on screen: the owner is looking at another one, and showing "
                          "yours would take it from them. Say what to look at instead.")
        _do(session, "tab.select", {"id": target["id"]})
        return f"tab {target.get('name')!r} shown"
    if action == "zoom":
        if not pane or tab or name is not None:
            raise Refused("zoom takes a pane")
        _, target = m.find_pane(pane)
        _do(session, "pane.zoom", {"pane": target["pane"]})
        return f"pane {pane} zoomed (or back to all panes, if it was)"
    if action == "rename":
        if not tab or pane or name is None:
            raise Refused("rename takes a tab and a name")
        target = m.find_tab(tab)
        why = _no_terminal(target, m.panes.get(str(target.get("id")), []))
        if why:
            raise Refused(why)
        if name == CHAT_TAB:
            raise Refused(f"{CHAT_TAB!r} names the space's docked chat")
        if name:
            _free_name(m, name, but=str(target.get("id")))
        _do(session, "tab.rename", {"id": target["id"], "name": name})
        return f"tab {tab} renamed {name!r}" if name else f"tab {tab} unnamed"
    raise Refused("action is one of select, zoom, rename")


def close(session: HubBase, tab: Optional[str] = None, pane: Optional[str] = None) -> str:
    """Close a mod pane or a tab of mods in the caller's space; never a terminal, never the chat."""
    if bool(tab) == bool(pane):
        raise Refused("give exactly one of tab and pane")
    m = mine(session)
    if pane:
        holder, target = m.find_pane(pane)
        if target.get("terminal") or not target.get("mod"):
            raise Refused(f"pane {pane} is a terminal: never closed here")
        if target.get("mod") == CHAT:
            raise Refused("that is the owner's chat with you: they close it themselves")
        tab_id = str(holder.get("id"))
        _do(session, "pane.close", {"pane": target["pane"]})
        back = (target.get("props") or {}).get(BACK) or {}
        zoom = back.get("zoom") if isinstance(back, dict) else ""
        if zoom and any(p.get("pane") == zoom for p in session.herdr.panes(tab_id)) \
                and session.herdr.zoomed(tab_id) != zoom:
            _do(session, "pane.zoom", {"pane": zoom})
            return f"pane {pane} ({target.get('mod')}) closed; pane {zoom} shown again as before"
        return f"pane {pane} ({target.get('mod')}) closed"
    target = m.find_tab(str(tab))
    panes = m.panes.get(str(target.get("id")), [])
    why = _no_terminal(target, panes)
    if why:
        raise Refused(why)
    if any(p.get("mod") == CHAT for p in panes) or target.get("name") == CHAT_TAB:
        raise Refused("that tab holds the owner's chat with you: they close it themselves")
    back = next(((p.get("props") or {}).get(BACK) for p in panes if (p.get("props") or {}).get(BACK)), None) or {}
    before = back.get("tab") if isinstance(back, dict) else None
    _do(session, "tab.close", {"id": target["id"], "confirmed": True})
    if before and target.get("active") and m.shown and any(t.get("id") == before for t in m.tabs()):
        _do(session, "tab.select", {"id": before})
        return f"tab {target.get('name')!r} closed; the tab it covered is shown again"
    return f"tab {target.get('name')!r} closed"


def shot(session: HubBase) -> str:
    """A PNG of the window, only while the caller's space is the one on screen."""
    if not mine(session).shown:
        raise Refused("your space isn't on screen, and the screenshot is of the whole window: refused")
    folder = session.spool.root / "shots"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    now = time.time()
    for old in folder.glob("*.png"):
        try:
            if now - old.stat().st_mtime > SHOTS_KEPT:
                old.unlink()
        except OSError:
            pass
    path = folder / f"{session.me}-{int(now * 1000)}.png"
    try:
        made = session.herdr.shot(str(path))
    except HerdrError as exc:
        raise Refused(f"Herdr: {exc}") from None
    if not mine(session).shown:     # the owner moved on while it was taken
        Path(made).unlink(missing_ok=True)
        raise Refused("your space left the screen while the screenshot was taken: refused")
    return f"the window as it is now: {made} (read it as an image; kept an hour)"


OPEN_SCHEMA = _schema({
    "mod": {**S, "enum": list(MODS), "default": DOC,
            "description": "doc: the file viewer (markdown, PDF, image, text); chat: your chat with the owner; "
                           "attention: the owner's Attention pane"},
    "path": {**S, "description": "the file, for doc"},
    "where": {**S, "enum": list(WHERE), "default": "here",
              "description": "here: a split beside you in your tab; overlay: over your tab until closed, "
                             "then the tab is back as it was; new_tab: a new tab in your space; replace: in "
                             "place of the same mod's pane in your tab. here, overlay and replace only while "
                             "your space is on screen"},
    "name": {**S, "description": "new_tab: the tab's name (default: the file's name)"},
    "show": {"type": "boolean", "default": True,
             "description": "new_tab: show it at once; only when your space is on screen"},
}, [])
ID_TAB = {**S, "description": "a tab id from herdr_space"}
ID_PANE = {**S, "description": "a pane id from herdr_space"}


def specs(session: HubBase) -> dict[str, ToolSpec]:
    """The managers' own-space Herdr tools."""
    if not session.manages:
        return {}
    entries: List[Tuple[str, str, dict, Callable[..., str]]] = [
        ("herdr_space", "Your Herdr space: its tabs (which is shown, which is yours) and what each pane "
            "holds (an agent, a terminal, or a mod and its file), and whether the space is on screen. "
            "Use it for the ids the other herdr_ tools take." + RULE,
            _schema({}, []), partial(space, session)),
        ("herdr_open", "Show the owner a file in the doc viewer (markdown, PDF, image, text), or open your "
            "chat or the Attention pane, in your space: beside you in your tab, in a new tab, or in place of "
            "the viewer already in your tab. Use it, not herdr-app or chat.py, when asked to open or show "
            "something here." + RULE,
            OPEN_SCHEMA, partial(open_view, session)),
        ("herdr_arrange", "In your space: select shows a tab (refused while another space is on screen: "
            "never take the screen from the owner), zoom shows one pane over its tab (or all again), rename "
            "names a tab that holds no terminal." + RULE,
            _schema({"action": {**S, "enum": ["select", "zoom", "rename"]}, "tab": ID_TAB, "pane": ID_PANE,
                     "name": {**S, "description": "rename: the new name; empty: back to its number"}},
                    ["action"]), partial(arrange, session)),
        ("herdr_close", "Close a pane or a tab you opened in your space: mods only; what it covered is shown "
            "again. A terminal (an agent's or a shell's) and the owner's chat are never closed here." + RULE,
            _schema({"tab": ID_TAB, "pane": ID_PANE}, []), partial(close, session)),
        ("herdr_shot", "A screenshot of the Herdr window, to check what you opened looks right; only while "
            "your space is the one on screen, else refused. Returns a PNG path to read." + RULE,
            _schema({}, []), partial(shot, session)),
    ]
    return _specs(entries)
