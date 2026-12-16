"""The manager chip's place in Herdr: its mod link, and its block at the right end of the top bar.

The chip (core/herdr/manager-chip) shows the manager's status while it runs, and Start manager when it
has gone (docs/design/manager-start.md). Attention's install-mod links it beside the Attention panel;
install-layout puts its block in the `attention` layout, once.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

NAME = "manager-chip"
FOLDER = Path("core") / "herdr" / NAME
BLOCK = NAME  # the chip's block in the layout
ROW = f"{NAME}-row"  # the row it shares with the tab bar
TABS = "tabs"  # Herdr's tab bar block (main.json)
WIDTH = 180  # px: "Start manager" and its icon, or the status, never cut


def link(home: Path, mods: Path) -> str:
    """Link mods/manager-chip to this home's chip and reload it; what was done."""
    return link_mod(home, mods, NAME)


def link_mod(home: Path, mods: Path, name: str) -> str:
    """Link mods/<name> to this home's core/herdr/<name> and reload it; what was done.

    A folder of its own, or a link to something that isn't that mod, is left alone and said.
    """
    folder = Path("core") / "herdr" / name
    target = mods / name
    mod = home / folder
    current = target.readlink() if target.is_symlink() else None
    if current is None and target.exists():
        return f"{target} is a folder of its own; left it alone"
    if current is not None and not current.as_posix().endswith(folder.as_posix()):
        return f"{target} links to {current}, not this mod; left it alone"
    if current != mod:
        target.unlink(missing_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(mod)
    os.utime(target, follow_symlinks=False)  # Herdr reloads a mod whose link changes
    return f"{target} -> {mod} already; reloaded" if current == mod else f"linked {target} -> {mod}"


def _find(node: dict[str, Any], ident: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    for child in node.get("children", []) or []:
        if child.get("id") == ident:
            return child, node
        found = _find(child, ident)
        if found[0] is not None:
            return found
    return (node, None) if node.get("id") == ident else (None, None)


def add(tree: dict[str, Any]) -> bool:
    """Put the chip right of the tab bar: the bar and the chip in a row, in the bar's place and height.

    Whether it was added (False: it is there already, or the layout has no tab bar block, which a
    newer Herdr may name otherwise: then nothing is changed).
    """
    if _find(tree, BLOCK)[0] is not None:
        return False
    tabs, parent = _find(tree, TABS)
    if tabs is None or parent is None:
        return False
    row: dict[str, Any] = {
        "id": ROW,
        "type": "row",
        "resizable": False,
        "children": [
            {**{k: v for k, v in tabs.items() if k != "size"}, "size": {"weight": 1}},
            {"id": BLOCK, "type": "block", "size": {"px": WIDTH}, "window_drag": True, "content": {"mod": NAME}},
        ],
    }
    if "size" in tabs:
        row["size"] = tabs["size"]
    parent["children"][parent["children"].index(tabs)] = row
    return True
