"""The views in Herdr's layout: one slot that shows the chat or Claude Code, with side panes beside it.

The layout cos owns (`attention`) has a tab block, `main`, where Herdr draws the shown tab. It is
replaced by a row: the slot, a stack whose children are `main` itself (Claude Code, as Herdr draws
the agent's tab) and each view's chat under its header; then each view's side panes, hidden but for
the shown space's; then the viewer (a file an agent showed, under its header), hidden until there is
one. Every header is the `space-view` mod (core/herdr/space-view), the tab block's pane headers too,
so the agent's row looks the same over Claude Code, over the chat and over the viewer. The mod reads
the views from `cos-views.json` in Herdr's home, which build() writes. The chat face is a row
(`<child>-body`) of framed columns: the chat under its header (`<child>-main`), then the terminal
panes split into the agent's tab, each under its own header, which the header mod adds so the chat
face shows them too; a build keeps those. Every column there, the viewer and the side panes are
framed and spaced the way Herdr frames the tab block's panes (look()), so both faces read as one
window.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from views.declare import View, collect
from views.overlay import OVERLAYS, write_json

MOD = "space-view"  # the header mod (core/herdr/space-view)
LAYOUT = "attention"  # the layout cos owns (core/bin/attention.py install-layout)
CONFIG = "cos-views.json"  # in Herdr's home: the views, for the header mod
AREA = "space-view-area"  # the row put where the tab block was
STACK = "space-view"  # the slot
TERMINAL = "main"  # the tab block (`{tab: "active"}`): Claude Code, as Herdr draws the agent's tab
VIEWER = "space-view-viewer"
OVERLAY = "space-view-overlay"  # the doc viewer in it, showing what an agent showed
HEADER_PX = 32  # Herdr's pane header height: every header in the view is this tall
VIEWER_PX = 640
BEFORE = ".before-views"  # beside the layout: what it was before the first build
RETIRED_HEADERS = ("chat-pane-header", "sheet-pane")  # pane headers the views' header replaces

Node = dict[str, Any]
PAINT = ("background", "border", "radius", "focus")  # what a frame sets on a node (the mod copies these)


class Look:
    """How Herdr draws the tab block's panes, as layout nodes can draw it.

    Each pane's frame, the space between panes, and the desk that shows through that space.
    """

    def __init__(self, frame: Node, gap: int, desk: str | Node | None) -> None:
        self.frame, self.gap, self.desk = frame, gap, desk

    def spaced(self, node: Node) -> Node:
        """A row or column that lays panes out: Herdr's gap between them, on its desk."""
        node["gap"] = self.gap
        if self.desk is not None:
            node["background"] = self.desk
        return node

    def framed(self, node: Node) -> Node:
        """A node drawn as one pane: its frame, as the tab block's panes have it."""
        for key in PAINT:
            node.pop(key, None)
        node.update(json.loads(json.dumps(self.frame)))
        return node


def _merge(base: Node, patch: Node) -> None:
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value


def look(tree: Node, chosen: Node | None = None) -> Look:
    """How the layout's tab block draws its panes, with the layout's options as `chosen` sets them.

    `chosen` is settings.json's `layouts.<layout>`; an option not there is at its default. Pane gaps
    "8", say, sets an 8 px gap on a "chrome" desk and a 1 px "border" frame with round corners.
    """
    main, _ = find(tree, TERMINAL)
    main = json.loads(json.dumps(main or {}))
    for name, option in (tree.get("options") or {}).items():
        if not isinstance(option, dict):
            continue
        value = (chosen or {}).get(name, option.get("default"))
        patch = (option.get("set") or {}).get(str(value)) if isinstance(option.get("set"), dict) else None
        if isinstance(patch, dict) and isinstance(patch.get(TERMINAL), dict):
            _merge(main, patch[TERMINAL])
    pane = (main.get("content") or {}).get("pane") or {}
    frame: Node = {"background": pane.get("background", "background")}
    if isinstance(pane.get("border"), dict):
        frame["border"] = pane["border"]
    radii = (pane.get("corners") or {}).get("radii") if isinstance(pane.get("corners"), dict) else None
    radius = max(radii) if isinstance(radii, list) and radii else pane.get("radius")
    if isinstance(radius, (int, float)) and radius:
        frame["radius"] = radius
    if isinstance(pane.get("focus"), dict):
        frame["focus"] = {"border": pane["focus"]}
    gap = pane.get("gap", 0)
    desk = main.get("background")
    spacing = int(gap) if isinstance(gap, (int, float)) else 0
    return Look(frame, spacing, desk if isinstance(desk, (str, dict)) else None)


def find(node: Node, key: str, parent: Node | None = None) -> tuple[Any, Any]:
    """(the node whose id is `key`, its parent), or (None, None)."""
    if node.get("id") == key:
        return node, parent
    for child in node.get("children", []) or []:
        found = find(child, key, node)
        if found[0] is not None:
            return found
    return None, None


def _header(node_id: str, props: Node) -> Node:
    return {"id": node_id, "type": "block", "size": {"px": HEADER_PX}, "content": {"mod": MOD, "props": props}}


def adopted(view: View, old: Node | None) -> list[Node]:
    """The panes the header mod put beside a view's chat in `old` (the slot as it was), to keep."""
    body, _ = find(old, f"{view.child}-body") if old else (None, None)
    prefix = f"{view.child}-pane-"
    return [c for c in (body or {}).get("children", []) if str(c.get("id", "")).startswith(prefix)]


def chat_child(view: View, kept: list[Node] | None = None, how: Look | None = None) -> Node:
    """The slot's chat face for a view: a row of panes framed as Herdr frames the tab's.

    The chat under its header first (the switch is on that header), then the panes kept beside it.
    """
    how = how or Look({}, 0, None)
    chat = {"mod": "chat", "props": {"thread": view.thread, "face": True}}
    chat_block = {"id": f"{view.child}-chat", "type": "block", "size": {"weight": 1}, "content": chat}
    main = how.framed({"id": f"{view.child}-main", "type": "column", "size": {"weight": 2},
                       "children": [_header(f"{view.child}-head", {"role": "chat", "space": view.space}), chat_block]})
    body = how.spaced({"id": f"{view.child}-body", "type": "row", "size": {"weight": 1},
                       "children": [main, *(how.framed(k) for k in kept or [])]})
    return {"id": view.child, "type": "column", "children": [body]}


def side_id(view: View) -> str:
    """The id of a view's side panes in the layout."""
    return f"{view.child}-side"


def side(view: View, how: Look | None = None) -> Node:
    """A view's side panes, left to right, hidden until its agent's tab is shown."""
    how = how or Look({}, 0, None)
    blocks = [
        how.framed({
            "id": f"{view.child}-{pane.name}",
            "type": "block",
            "content": {"mod": pane.mod, "props": pane.props},
            "size": {"px": pane.px},
        })
        for pane in view.side
    ]
    width = sum(p.px for p in view.side) + how.gap * max(len(blocks) - 1, 0)
    return how.spaced({"id": side_id(view), "type": "row", "hidden": True, "size": {"px": width}, "children": blocks})


def viewer(how: Look | None = None) -> Node:
    """The viewer: what an agent showed, under a header, hidden until there is something."""
    doc = {"id": OVERLAY, "type": "block", "size": {"weight": 1}, "content": {"mod": "doc", "props": {"follow": MOD}}}
    return (how or Look({}, 0, None)).framed({
        "id": VIEWER,
        "type": "column",
        "hidden": True,
        "size": {"px": VIEWER_PX},
        "children": [_header(f"{VIEWER}-head", {"role": "viewer"}), doc],
    })


def config(views: list[View], overlays: str) -> Node:
    """What the header mod is told (CONFIG): the layout's ids, each view, the overlays file."""
    listed = [
        {
            "space": v.space,
            "tab": v.tab,
            "thread": v.thread,
            "front": v.front,
            "child": v.child if v.chat else None,
            "side": side_id(v) if v.side else None,
        }
        for v in views
    ]
    return {"stack": STACK, "terminal": TERMINAL, "viewer": VIEWER, "overlays": overlays, "views": listed}


def _pane_header(main: Node) -> None:
    """Every pane of the tab block gets the views' header, as tall as Herdr's."""
    pane = main["content"].setdefault("pane", {})
    header = pane.get("header") if isinstance(pane.get("header"), dict) else {}
    mod = (header.get("content") or {}).get("mod")
    if mod not in (None, MOD, *RETIRED_HEADERS):
        return  # someone else's header: theirs stays
    header["content"] = {"mod": MOD}
    header["height"] = HEADER_PX
    header.setdefault("program_background", True)
    pane["header"] = header


def apply(tree: Node, views: list[View], chosen: Node | None = None) -> bool:
    """Put the slot, the side panes and the viewer where the layout's tab block is, or bring them up to date.

    Whether the tree changed. ValueError when the layout has no tab block `main`. `chosen`: the
    layout's options as the owner set them (look()).
    """
    before = json.dumps(tree, sort_keys=True)
    main, parent = find(tree, TERMINAL)
    if main is None or parent is None or (main.get("content") or {}).get("tab") != "active":
        raise ValueError(f"the layout has no tab block {TERMINAL!r} (a newer Herdr?): no views; nothing was changed")
    _pane_header(main)
    how = look(tree, chosen)  # before `main` moves into the slot
    area, holder = find(tree, AREA)
    if area is None:
        area = {"id": AREA, "type": "row", "children": []}
        if "size" in main:
            area["size"] = main.pop("size")
        parent["children"][parent["children"].index(main)] = area
    elif holder is None:
        raise ValueError(f"{AREA!r} is the layout's root: nothing was changed")
    stack, _ = find(area, STACK)
    active = (stack or {}).get("active")
    children = [main, *(chat_child(v, adopted(v, stack), how) for v in views if v.chat)]
    slot: Node = {"id": STACK, "type": "stack", "size": {"weight": 1}, "children": children}
    slot["active"] = active if active in [c["id"] for c in children] else TERMINAL
    area["children"] = [slot, *(side(v, how) for v in views if v.side), viewer(how)]
    how.spaced(area)
    return json.dumps(tree, sort_keys=True) != before


def link_mods(mods: Path, views: list[View]) -> list[str]:
    """Link each initiative's own mod into Herdr's mods/ under its pane's name; what was done.

    A link already there to another folder is moved to this one; a real folder of that name is
    left alone and said.
    """
    said = []
    for pane in (p for v in views for p in v.side):
        if pane.folder is None:
            continue
        link = mods / pane.mod
        if link.is_symlink():
            if link.readlink() == pane.folder:
                continue
            link.unlink()
        elif link.exists():
            said.append(f"{link} is a folder, not a link: left alone, so the pane {pane.name!r} shows that mod")
            continue
        mods.mkdir(parents=True, exist_ok=True)
        link.symlink_to(pane.folder, target_is_directory=True)
        said.append(f"linked {link} -> {pane.folder}")
    return said


def shown_spaces(herdr_home: Path) -> list[str]:
    """The spaces with a view in the window: its layout is the one cos owns, and CONFIG lists them.

    [] when the window shows another layout or none has a view.
    """
    try:
        name = json.loads((herdr_home / "shared.json").read_text(encoding="utf-8")).get("layout") or "main"
        told = json.loads((herdr_home / CONFIG).read_text(encoding="utf-8"))
        tree = json.loads((herdr_home / "layouts" / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, AttributeError):
        return []
    if find(tree, AREA)[0] is None or not isinstance(told, dict):
        return []
    return [str(v.get("space")) for v in told.get("views", []) if isinstance(v, dict)]


def picked(herdr_home: Path) -> Node:
    """The options the owner set on the layout cos owns (Settings > Look), from Herdr's settings."""
    try:
        told = json.loads((herdr_home / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    mine = (told.get("layouts") or {}).get(LAYOUT) if isinstance(told, dict) else None
    return mine if isinstance(mine, dict) else {}


def build(home: Path, herdr_home: Path) -> list[str]:
    """Bring the layout cos owns up to date with every view, and link the initiatives' own mods.

    What was done or is wrong, in plain words. Nothing is written when nothing changed, and nothing
    at all without that layout (attention.py install-layout makes it). The first build keeps the
    layout as it was beside it (BEFORE), to go back to.
    """
    views, problems = collect(home, herdr_home / "mods")
    said = [f"view: {p}" for p in problems]
    target = herdr_home / "layouts" / f"{LAYOUT}.json"
    if not target.is_file():
        return [*said, f"no {target}: the views need it (core/bin/attention.py install-layout makes it)"]
    try:
        text = target.read_text(encoding="utf-8")
        tree = json.loads(text)
        changed = apply(tree, views, picked(herdr_home))
    except ValueError as exc:
        return [*said, f"{target}: {exc}"]
    said += link_mods(herdr_home / "mods", views)
    told = config(views, str(herdr_home / OVERLAYS))
    try:
        known = json.loads((herdr_home / CONFIG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = None
    if known != told:
        write_json(herdr_home / CONFIG, told)
    if changed:
        backup = target.with_name(f"{target.name}{BEFORE}")
        if not backup.exists():  # the layout as it was before any view, to go back to
            backup.write_text(text, encoding="utf-8")
            said.append(f"the layout as it was is kept in {backup}")
        write_json(target, tree)
    if changed or known != told:
        said.append(f"the views of {', '.join(v.space for v in views) or 'no space'} are in {target}")
    return said
