"""The side panes go with the face: Chat and Terminal show the same panes beside the conversation.

A manager's Chat and its Claude Code terminal are two Herdr tabs of its space, each with its own split
tree (docs/design/views.md). The panes beside the conversation (the project's panes, the file
viewer, the TODO pane, Attention) are mod panes; whichever face they were opened in, they belong
beside both. So when the face changes, the space view's header (core/herdr/space-view) has them
carried, in one change of Herdr's layout document, from the tab left to the tab shown:

- **What moves**: every part of the tab's tree made only of mod panes, the chat excepted. Terminals
  and chats never move: the agent's terminal stays where `cos restart`, the hub and Discuss find it,
  and a shell split beside it stays with it.
- **How it lands**: each part where it was beside the conversation (right of it, under it), at the
  share of the width or height it had, with the tab's own tree in the conversation's place. The
  pane ids stay, so a pane's props and state go with it.
- Moving them back the next time puts them where they were. Panes already in the tab shown stay.

Pure functions on the document's `spaces` (the value of doc.get "herdr-app"); the CLI that reads and
writes the document is core/bin/carry-panes.py.
"""

from __future__ import annotations

import uuid
from typing import Any

Node = dict[str, Any]
CHAT = "chat"  # the chat mod: a conversation, never a side pane


def side(node: Node) -> bool:
    """Whether every pane under `node` is a mod pane other than a chat."""
    if node.get("type") == "block":
        content = node.get("content") or {}
        mod = content.get("mod")
        return bool(mod) and mod != CHAT and not content.get("terminal")
    kids = node.get("children") or []
    return bool(kids) and all(side(k) for k in kids)


def _weight(node: Node) -> float:
    size = node.get("size") or {}
    w = size.get("weight")
    return float(w) if isinstance(w, (int, float)) and not isinstance(w, bool) else 1.0


def _lift(node: Node, groups: list[tuple[str, list[Node], list[Node]]]) -> None:
    """Take the side parts out of `node`'s tree, innermost first, as (type, children, kept)."""
    kids = node.get("children") or []
    kept = [k for k in kids if not side(k)]
    for k in kept:
        _lift(k, groups)
    if kept and len(kept) != len(kids):
        groups.append((str(node.get("type")), list(kids), kept))
        node["children"] = kept


def _flatten(node: Node) -> None:
    """A container left holding one container takes its place (a round trip leaves no nesting)."""
    for child in node.get("children") or []:
        _flatten(child)
    while len(node.get("children") or []) == 1 and (node["children"][0].get("children")):
        inner = node["children"][0]
        node["type"], node["children"] = inner["type"], inner["children"]


def _tabs(spaces: list[Node], source: str, target: str) -> tuple[Node, Node] | None:
    """Tabs `source` and `target` when they are two tabs of one space, each with a tree."""
    for space in spaces:
        tabs = {t.get("id"): t for t in space.get("tabs") or []}
        if source in tabs and target in tabs and source != target:
            src, dst = tabs[source], tabs[target]
            return (src, dst) if src.get("root") and dst.get("root") else None
    return None


def _anchor(root: Node, kept: list[Node]) -> Node:
    """The tab's tree in the conversation's place, at the share the parts that stay had."""
    weight = {"weight": sum(_weight(k) for k in kept)}
    inner = root.get("children") or []
    if root.get("type") == "block":
        return {**root, "size": weight}
    if len(inner) == 1:  # its one pane itself, not a container of it
        return {**inner[0], "size": weight}
    return {**root, "id": "s" + uuid.uuid4().hex, "size": weight}


def carry(spaces: list[Node], source: str, target: str) -> bool:
    """Move tab `source`'s side panes into tab `target` of the same space, in place; whether any moved."""
    pair = _tabs(spaces, source, target)
    if pair is None:
        return False
    src, dst = pair
    groups: list[tuple[str, list[Node], list[Node]]] = []
    _lift(src["root"], groups)
    if not groups:
        return False
    root = dst["root"]
    for axis, children, kept in groups:
        anchor = _anchor(root, kept)
        placed = [
            anchor if child is kept[0] else child
            for child in children
            if child is kept[0] or not any(child is k for k in kept)
        ]
        root = {"type": axis, "id": dst["root"].get("id", target), "children": placed}
    dst["root"] = root
    _flatten(src["root"])
    _flatten(dst["root"])
    return True
