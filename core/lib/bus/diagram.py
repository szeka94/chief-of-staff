"""Draw the same edges and leaves the classifier evaluates."""

from __future__ import annotations

from collections.abc import Iterator

from bus.tree import Drop, Keep, Lookup, Model, Pick, Raise, Route, Rule, Tree, edges


def _describe(node: Tree | None) -> str:
    if isinstance(node, (Rule, Pick, Lookup, Model)):
        return f"{type(node).__name__} {node.name}"
    if isinstance(node, Route):
        return f"Route: {' → '.join(node.owner_chain)}" + (f"; FYI: {', '.join(node.fyi)}" if node.fyi else "")
    if isinstance(node, Raise):
        return f"Raise: {node.kind}"
    if isinstance(node, Drop):
        return f"Drop: {node.reason}"
    if isinstance(node, Keep):
        return "Keep"
    return "no branch" if node is None else "UNSURE"


def _rows(root: Tree) -> Iterator[tuple[int, int, int, str, str]]:
    pending: list[tuple[int, int, str, Tree | None, frozenset[int]]] = [(0, -1, "", root, frozenset())]
    ident = 0
    while pending:
        depth, parent, edge, node, ancestors = pending.pop()
        if id(node) in ancestors:
            raise ValueError("cannot draw a tree with a cycle")
        yield ident, parent, depth, edge, _describe(node)
        if node is not None:
            for label, _, child in reversed(tuple(edges(node))):
                pending.append((depth + 1, ident, label, child, ancestors | {id(node)}))
        ident += 1


def outline(root: Tree) -> str:
    """Render a text outline in branch order, including fallbacks."""
    return "\n".join("  " * depth + (f"{edge}: " if depth else "") + text for _, _, depth, edge, text in _rows(root))


def _escape(text: str) -> str:
    return "".join(f"#{ord(char)};" if char in '"#&<>|[]\n\r' else char for char in text)


def mermaid(root: Tree) -> str:
    """Render a Mermaid top-down flowchart with distinct ids for each branch."""
    lines = ["graph TD"]
    for ident, parent, _, edge, text in _rows(root):
        lines.append(f'  n{ident}["{_escape(text)}"]')
        if parent >= 0:
            lines.append(f'  n{parent} -->|"{_escape(edge)}"| n{ident}')
    return "\n".join(lines)
