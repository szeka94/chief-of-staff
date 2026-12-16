"""One view per agent space: the panes a space shows in front of its agent, declared in `[view]`.

The manager's space and each initiative manager's show one face at a time under a header row
(core/herdr/space-view): the base panes the owner declared (the chat by default), the agent's own
terminal as Herdr draws its tab, or a file an agent showed on top (the overlay). Herdr can show one
of several things in the same place with a layout `stack`, but a layout belongs to the window, not
to a space. So the stack holds every declared view as a child of its own, and the header selects the
shown space's child, remembering each space's face while the window is open.

`[view]` lives in `initiatives/<i>/initiative.toml` and, for the manager, in `manager.toml`:

    [view]
    front = "chat"              # what a start shows: chat (default) or terminal
    panes = ["chat", "board"]   # left to right; default ["chat"]
    arrange = "row"             # or "column": stacked top to bottom

    [view.board]                # a pane that isn't a shipped name
    mod = "herdr/board"         # a mod folder of the initiative's (linked as mods/<i>-board), or a
                                # mod already in Herdr's mods/
    width = 360                 # px (height in a column); panes without one share the rest
    column = "doing"            # every other key is a prop the mod gets

It is flat on purpose: manager.toml's reader takes no inline tables. The overlay is not declared:
an agent shows a file with `show`, and it goes on top until closed (docs/design/views.md).

declare.py reads it, layout.py puts every view in Herdr's layout, overlay.py keeps what is on top.
"""

from __future__ import annotations

from views.declare import Owner, Pane, View, collect, read
from views.layout import AREA, HEADER, MOD, OVERLAY, STACK, TERMINAL, apply, build, find, shown_spaces
from views.overlay import OVERLAYS, close, overlays, show

__all__ = [
    "AREA",
    "HEADER",
    "MOD",
    "OVERLAY",
    "OVERLAYS",
    "STACK",
    "TERMINAL",
    "Owner",
    "Pane",
    "View",
    "apply",
    "build",
    "close",
    "collect",
    "find",
    "overlays",
    "read",
    "show",
    "shown_spaces",
]
