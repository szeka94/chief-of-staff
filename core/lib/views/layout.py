"""The views in Herdr's layout: one slot that shows the chat or Claude Code, with side panes beside it.

The layout cos owns (`attention`) has a tab block, `main`, where Herdr draws the shown tab. It is
replaced by a row: the slot, a stack whose children are `main` itself (Claude Code, as Herdr draws
the agent's tab) and each view's chat under its header; then each view's side panes, hidden but for
the shown space's; then the viewer (a file an agent showed, under its header), hidden until there is
one. Every header is the `space-view` mod (core/herdr/space-view), the tab block's pane headers too,
so the agent's row looks the same over Claude Code, over the chat and over the viewer. The mod reads
the views from `cos-views.json` in Herdr's home, which build() writes. The chat sits in a row
(`<child>-body`) where the header mod adds the terminal panes split into the agent's tab, so the chat
face shows them too; a build keeps those.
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


def chat_child(view: View, kept: list[Node] | None = None) -> Node:
    """The slot's chat face for a view: the header over a row of the chat and the panes kept beside it."""
    chat = {"mod": "chat", "props": {"thread": view.thread, "face": True}}
    chat_block = {"id": f"{view.child}-chat", "type": "block", "size": {"weight": 2}, "content": chat}
    return {
        "id": view.child,
        "type": "column",
        "children": [
            _header(f"{view.child}-head", {"role": "chat", "space": view.space}),
            {"id": f"{view.child}-body", "type": "row", "size": {"weight": 1}, "children": [chat_block, *(kept or [])]},
        ],
    }


def side_id(view: View) -> str:
    """The id of a view's side panes in the layout."""
    return f"{view.child}-side"


def side(view: View) -> Node:
    """A view's side panes, left to right, hidden until its agent's tab is shown."""
    blocks = [
        {
            "id": f"{view.child}-{pane.name}",
            "type": "block",
            "content": {"mod": pane.mod, "props": pane.props},
            "size": {"px": pane.px},
        }
        for pane in view.side
    ]
    width = sum(p.px for p in view.side)
    return {"id": side_id(view), "type": "row", "hidden": True, "size": {"px": width}, "children": blocks}


def viewer() -> Node:
    """The viewer: what an agent showed, under a header, hidden until there is something."""
    doc = {"id": OVERLAY, "type": "block", "size": {"weight": 1}, "content": {"mod": "doc", "props": {"follow": MOD}}}
    return {
        "id": VIEWER,
        "type": "column",
        "hidden": True,
        "size": {"px": VIEWER_PX},
        "children": [_header(f"{VIEWER}-head", {"role": "viewer"}), doc],
    }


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


def apply(tree: Node, views: list[View]) -> bool:
    """Put the slot, the side panes and the viewer where the layout's tab block is, or bring them up to date.

    Whether the tree changed. ValueError when the layout has no tab block `main`.
    """
    before = json.dumps(tree, sort_keys=True)
    main, parent = find(tree, TERMINAL)
    if main is None or parent is None or (main.get("content") or {}).get("tab") != "active":
        raise ValueError(f"the layout has no tab block {TERMINAL!r} (a newer Herdr?): no views; nothing was changed")
    _pane_header(main)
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
    children = [main, *(chat_child(v, adopted(v, stack)) for v in views if v.chat)]
    slot: Node = {"id": STACK, "type": "stack", "size": {"weight": 1}, "children": children}
    slot["active"] = active if active in [c["id"] for c in children] else TERMINAL
    area["children"] = [slot, *(side(v) for v in views if v.side), viewer()]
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
        changed = apply(tree, views)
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
