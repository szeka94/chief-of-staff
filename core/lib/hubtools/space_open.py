"""herdr_open: show the owner a file, or open the chat or the Attention pane, in the caller's space.

`overlay`, the default, puts a file on top of the space's own view (core/lib/views/) when the
window shows one for it: the header brings it up at once, or when the owner opens the space, so it
needs no split and works off screen too; herdr_close with no tab or pane takes it away. A space with
no view gets the older overlay: a split zoomed over the tab, only while the space is on screen.
"""

from __future__ import annotations

from pathlib import Path

import paths
import policy
import views
from attention import herdr_home
from chat import settings
from herdr import HerdrError
from hub import MANAGER

from .base import HubBase, Refused
from .space_mine import ATTENTION, BACK, CHAT, CHAT_TAB, DOC, Json, Mine, do, free_name, mine, sync

MODS = (DOC, CHAT, ATTENTION)
WHERE = ("here", "overlay", "new_tab", "replace")


def _own_thread(session: HubBase) -> str:
    return "manager" if session.role == MANAGER else session.inst.initiative


def _doc(path: str | None) -> tuple[Json, str]:
    if not path:
        raise Refused("the doc viewer needs a path")
    file = paths.absolute(Path(path).expanduser()).resolve()
    if any(secret in file.parts for secret in policy.OWNER_SECRETS):
        raise Refused("that file is the owner's secret: it is never shown")
    if not file.is_file():
        raise Refused(f"no file at {file}")
    return {"path": str(file)}, str(file)


def _props(session: HubBase, mod: str, path: str | None) -> tuple[Json, str]:
    """The mod's props and what to call it in the answer."""
    if mod == DOC:
        return _doc(path)
    if path:
        raise Refused(f"path is for the doc viewer, not {mod}")
    if mod == ATTENTION:
        return {"opened": int(session.now() * 1000)}, "the Attention pane"
    try:
        on = session.manager_home is not None and settings.enabled(session.manager_home)
    except (OSError, ValueError) as exc:
        raise Refused(f"chat setting: {exc}") from None
    if not on:
        raise Refused("chat is off in this home ([chat] enabled)")
    return {"thread": _own_thread(session)}, "your chat"


def open_view(
    session: HubBase,
    mod: str = DOC,
    path: str | None = None,
    where: str = "overlay",
    name: str | None = None,
    *,
    show: bool = True,
) -> str:
    """Open a file in the doc viewer, or a mod, in the caller's space."""
    if mod not in MODS:
        raise Refused(f"no mod {mod!r} here: {', '.join(MODS)}")
    if where not in WHERE:
        raise Refused(f"where is one of {', '.join(WHERE)}")
    props, what = _props(session, mod, path)
    m = mine(session)
    if where == "new_tab":
        return f"opened {what} in a new tab " + _new_tab(session, m, mod, props, name, show=show)
    if name:
        raise Refused("name is for new_tab")
    if where == "overlay" and mod == DOC and m.has_view():
        views.show(herdr_home(), m.name, props["path"], session.now())
        sync(session)
        seen = "on screen now" if m.shown else "it comes up when the owner opens your space"
        return f"{what} is on top of your space's view ({seen}); herdr_close with no tab or pane takes it away"
    if not m.shown:
        raise Refused(
            "your space isn't on screen, and a split could show it: use where new_tab (it opens without switching)"
        )
    return _split(session, m, mod, props, what, where)


def _new_tab(session: HubBase, m: Mine, mod: str, props: Json, name: str | None, *, show: bool) -> str:
    if mod == ATTENTION:
        raise Refused("the Attention pane is never a tab of its own: use here")
    title = name or (Path(props["path"]).name if mod == DOC else CHAT_TAB)
    free_name(m, title)
    focus = bool(show and m.shown)
    shown = next((t.get("id") for t in m.tabs() if t.get("active")), None)
    if focus and shown:
        props[BACK] = {"tab": shown}
    made = do(session, "tab.new", {"space": m.space["id"], "name": title, "mod": mod, "props": props, "focus": focus})
    tab_id = made.get("tab") or made.get("id") or _made_tab(session, m, title)
    seen = "shown" if focus else "not shown" + ("" if m.shown else " (your space isn't on screen)")
    return f"{title!r} (tab {tab_id}), {seen}"


def _made_tab(session: HubBase, m: Mine, name: str) -> str:
    before = {t.get("id") for t in m.tabs()}
    try:
        after = next((s for s in session.herdr.snapshot().spaces if s.get("id") == m.space["id"]), {})
    except HerdrError:
        return "?"
    return next(
        (str(t.get("id")) for t in after.get("tabs") or [] if t.get("id") not in before and t.get("name") == name), "?"
    )


def _split(session: HubBase, m: Mine, mod: str, props: Json, what: str, where: str) -> str:
    tab_id = str(m.tab.get("id"))
    panes = m.panes.get(tab_id, [])
    same = [p for p in panes if p.get("mod") == mod]
    if mod in (CHAT, ATTENTION) and same:
        raise Refused(f"{what} is open in your tab already (pane {same[0].get('pane')})")
    if where == "overlay":
        props[BACK] = {"zoom": session.herdr.zoomed(tab_id)}
    if where == "replace":
        for old in same:
            back = (old.get("props") or {}).get(BACK)
            if back:  # the one replaced covered a view: the new one goes back to it
                props[BACK] = back
            do(session, "pane.close", {"pane": old["pane"]})
    anchor = (
        next((p for p in panes if p.get("mod") == CHAT), None)
        or next((p for p in panes if p.get("terminal") == session.me), None)
        or next((p for p in panes if p.get("terminal")), None)
    )
    if anchor is None:
        raise Refused("no pane of yours to open it beside")
    made = do(session, "pane.split", {"direction": "right", "pane": anchor["pane"], "mod": mod, "props": props})
    pane = str(made.get("pane") or "?")
    if where == "overlay" and made.get("pane"):
        do(session, "pane.zoom", {"pane": made["pane"]})
        return f"opened {what} over your tab (pane {pane}); herdr_close on it brings back what it covered"
    replaced = f", replacing {len(same)}" if where == "replace" and same else ""
    return f"opened {what} beside you in your tab (pane {pane}{replaced})"
