"""The sidebar of the `attention` layout: the manager apart, the initiatives, and no Agents list.

Herdr's sidebar is its `sheet-side` mod in blocks: `spaces` (every space), `agents` (every agent and
its status) and the top and foot rows. install-layout (core/bin/attention.py) makes it, once:

- the Manager block (`manager-block`, the manager chip with props {part: "sidebar"}) at the top of
  the lists: the manager, its status, a click to its tab; Start manager when it has gone;
- the `spaces` block drawn by our Initiatives list (core/herdr/initiatives): every space but the
  manager's, under the name "Initiatives", a ticket run's space under its initiative;
- the Initiatives list's keys (its keys.json) merged into the owner's, under `layout:attention`:
  next/previous space in the list's order, skipping the manager's space (a key already bound there
  is left as it is);
- the Specialists section (`specialists-section`, core/herdr/specialists) under the Initiatives:
  every specialist class, and Run into the space shown; folded to its heading at first;
- the `agents` block taken out: what needs the owner comes through Attention instead (an agent
  stopped at a dialog in its terminal raises an item itself: core/lib/hubtools/relay.py).

docs/design/attention.md, "The window", has the design.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import manager_chip
from herdr_keys import merge_keys

NAME = "initiatives"  # the Initiatives list's mod (core/herdr/initiatives)
SPACES = "spaces"  # Herdr's block of the spaces list (main.json)
AGENTS = "agents"  # Herdr's block of the agents list
MANAGER = "manager-block"  # the Manager block
MANAGER_PX = 66  # a heading and one row
SPECIALISTS = "specialists-section"  # the Specialists section's block
SPECIALISTS_MOD = "specialists"  # its mod (core/herdr/specialists)
FOLDED_PX = 30  # its heading alone (main.js FOLDED_PX)


def link(home: Path, mods: Path) -> str:
    """Link the Initiatives list's and the Specialists section's mods; what was done.

    Each is reloaded, and the list's keys are merged into the owner's.
    """
    done = f"{manager_chip.link_mod(home, mods, NAME)}; {manager_chip.link_mod(home, mods, SPECIALISTS_MOD)}"
    mod = home / "core" / "herdr" / NAME
    if not (mods / NAME).is_symlink() or (mods / NAME).readlink() != mod:
        return done                     # not our list there: its keys aren't ours to add either
    keys = mods.parent / "keys.json"
    try:
        added = merge_keys(keys, mod / "keys.json")
    except ValueError as e:
        return f"{done}; {e}"
    return f"{done}; added to {keys}: {', '.join(added)}" if added else done


def _find(node: dict[str, Any], ident: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    for child in node.get("children", []) or []:
        if child.get("id") == ident:
            return child, node
        found = _find(child, ident)
        if found[0] is not None:
            return found
    return (node, None) if node.get("id") == ident else (None, None)


def initiatives(tree: dict[str, Any]) -> bool:
    """Draw the `spaces` block with the Initiatives list; whether it changed.

    False: it does already, or the layout has no such block, which a newer Herdr may name
    otherwise: then nothing changes.
    """
    spaces, _ = _find(tree, SPACES)
    if spaces is None or (spaces.get("content") or {}).get("mod") == NAME:
        return False
    spaces["content"] = {"mod": NAME}
    return True


def drop_agents(tree: dict[str, Any]) -> bool:
    """Take the Agents list out of the sidebar; whether it was there."""
    agents, parent = _find(tree, AGENTS)
    if agents is None or parent is None:
        return False
    parent["children"].remove(agents)
    return True


def add_manager(tree: dict[str, Any]) -> bool:
    """Put the Manager block over the spaces list, in its column; whether it was added.

    False: it is there already, or there is no spaces list to put it over.
    """
    if _find(tree, MANAGER)[0] is not None:
        return False
    spaces, column = _find(tree, SPACES)
    if spaces is None or column is None:
        return False
    column["children"].insert(
        column["children"].index(spaces),
        {
            "id": MANAGER,
            "type": "block",
            "size": {"px": MANAGER_PX},
            "content": {"mod": manager_chip.NAME, "props": {"part": "sidebar"}},
        },
    )
    return True


def add_specialists(tree: dict[str, Any]) -> bool:
    """Put the Specialists section under the spaces list, folded to its heading; whether it was added.

    False: it is there already, or there is no spaces list to put it under.
    """
    if _find(tree, SPECIALISTS)[0] is not None:
        return False
    spaces, column = _find(tree, SPACES)
    if spaces is None or column is None:
        return False
    column["children"].insert(
        column["children"].index(spaces) + 1,
        {"id": SPECIALISTS, "type": "block", "size": {"px": FOLDED_PX}, "content": {"mod": SPECIALISTS_MOD}},
    )
    return True
