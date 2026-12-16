"""The views in Herdr's layout: a header row over a stack that holds every space's view.

The layout cos owns (`attention`) has a tab block, `main`, where Herdr draws the shown tab. It is
wrapped in a column: the header (core/herdr/space-view) over a stack whose children are `main` (the
agent's terminal face), the overlay (the doc viewer, following what the header shows on top) and one
child per view. The header selects the shown space's child.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from views.declare import View, collect
from views.overlay import OVERLAYS, write_json

MOD = "space-view"  # the header mod (core/herdr/space-view)
LAYOUT = "attention"  # the layout cos owns (core/bin/attention.py install-layout)
AREA = "space-view-area"  # the column put where the tab block was: header + stack
HEADER = "space-view-header"
STACK = "space-view"
TERMINAL = "main"  # the tab block (`{tab: "active"}`): the agent's terminal face
OVERLAY = "space-view-overlay"  # the doc viewer showing what an agent showed
HEADER_PX = 36
RETIRED_HEADER = "chat-pane-header"  # the pane header of the pane-docked chat, retired by views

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


def child(view: View) -> Node:
    """The stack child showing a view's base panes."""
    blocks = [
        {
            "id": f"{view.child}-{pane.name}",
            "type": "block",
            "content": {"mod": pane.mod, "props": pane.props},
            "size": {"px": pane.px} if pane.px else {"weight": 1},
        }
        for pane in view.panes
    ]
    return {"id": view.child, "type": view.arrange, "children": blocks}


def header_props(views: list[View], overlays: str) -> Node:
    """What the header mod is told: the stack's ids, each view's space, tab and child, the overlays file."""
    listed = [{"space": v.space, "tab": v.tab, "child": v.child, "front": v.front, "thread": v.thread} for v in views]
    return {"stack": STACK, "terminal": TERMINAL, "overlay": OVERLAY, "overlays": overlays, "views": listed}


def _wrap(main: Node, parent: Node) -> Node:
    """Put the header and the stack where the tab block was; the stack."""
    area: Node = {"id": AREA, "type": "column", "children": []}
    if "size" in main:
        area["size"] = main.pop("size")
    parent["children"][parent["children"].index(main)] = area
    stack: Node = {"id": STACK, "type": "stack", "active": TERMINAL, "size": {"weight": 1}, "children": [main]}
    header = {"id": HEADER, "type": "block", "size": {"px": HEADER_PX}, "content": {"mod": MOD}}
    area["children"] = [header, stack]
    return stack


def apply(tree: Node, views: list[View], overlays: str) -> bool:
    """Put the header and the stack in the layout where its tab block is, or bring them up to date.

    Whether the tree changed. ValueError when the layout has no tab block `main`.
    """
    before = json.dumps(tree, sort_keys=True)
    main, parent = find(tree, TERMINAL)
    if main is None or parent is None or (main.get("content") or {}).get("tab") != "active":
        raise ValueError(f"the layout has no tab block {TERMINAL!r} (a newer Herdr?): no views; nothing was changed")
    header = (((main.get("content") or {}).get("pane") or {}).get("header") or {}).get("content") or {}
    if header.get("mod") == RETIRED_HEADER:
        header["mod"] = "sheet-pane"
    stack = parent if parent.get("id") == STACK else _wrap(main, parent)
    head, _ = find(tree, HEADER)
    head["content"] = {"mod": MOD, "props": header_props(views, overlays)}
    overlay = {"id": OVERLAY, "type": "block", "content": {"mod": "doc", "props": {"follow": MOD}}}
    stack["children"] = [main, overlay, *(child(v) for v in views)]
    if stack.get("active") not in [c["id"] for c in stack["children"]]:
        stack["active"] = TERMINAL
    return json.dumps(tree, sort_keys=True) != before


def link_mods(mods: Path, views: list[View]) -> list[str]:
    """Link each initiative's own mod into Herdr's mods/ under its pane's name; what was done.

    A link already there to another folder is moved to this one; a real folder of that name is
    left alone and said.
    """
    said = []
    for pane in (p for v in views for p in v.panes):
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
    """The spaces with a view in the layout the window shows (its header's props).

    [] when it shows another layout or none has a view.
    """
    try:
        name = json.loads((herdr_home / "shared.json").read_text(encoding="utf-8")).get("layout") or "main"
        tree = json.loads((herdr_home / "layouts" / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, AttributeError):
        return []
    head, _ = find(tree, HEADER)
    listed = ((head or {}).get("content") or {}).get("props", {}).get("views", [])
    return [str(v.get("space")) for v in listed if isinstance(v, dict)]


def build(home: Path, herdr_home: Path) -> list[str]:
    """Bring the layout cos owns up to date with every view, and link the initiatives' own mods.

    What was done or is wrong, in plain words. Nothing is written when nothing changed, and nothing
    at all without that layout (attention.py install-layout makes it).
    """
    views, problems = collect(home, herdr_home / "mods")
    said = [f"view: {p}" for p in problems]
    target = herdr_home / "layouts" / f"{LAYOUT}.json"
    if not target.is_file():
        return [*said, f"no {target}: the views need it (core/bin/attention.py install-layout makes it)"]
    try:
        tree = json.loads(target.read_text(encoding="utf-8"))
        changed = apply(tree, views, str(herdr_home / OVERLAYS))
    except ValueError as exc:
        return [*said, f"{target}: {exc}"]
    said += link_mods(herdr_home / "mods", views)
    if changed:
        write_json(target, tree)
        said.append(f"the views of {', '.join(v.space for v in views) or 'no space'} are in {target}")
    return said
