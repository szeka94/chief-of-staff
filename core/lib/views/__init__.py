"""Native Chat and Terminal tabs for each manager, with shared side panes and a file viewer.

`[view]` lives in `initiatives/<i>/initiative.toml` and, for the manager, in `manager.toml`:

    [view]
    front = "chat"         # what the slot shows after a start: chat (default) or terminal
    side = ["board"]       # panes beside the slot, left to right; default none ("attention" is shipped)

    [view.board]           # a side pane that isn't shipped
    mod = "herdr/board"    # a mod folder of the initiative's (linked as mods/<i>-board), or a
                           # mod already in Herdr's mods/
    width = 360            # px (default 360)
    column = "doing"       # every other key is a prop the mod gets

It is flat on purpose: manager.toml's reader takes no inline tables. The viewer is not declared: an
agent shows a file with `show`, and it stays beside the slot until closed (docs/design/views.md).

declare.py reads it, layout.py puts every view in Herdr's layout, overlay.py keeps what each viewer shows.
"""

from __future__ import annotations

from views.declare import Owner, Pane, View, collect, read
from views.layout import (
    AREA,
    CONFIG,
    LAYOUT,
    MOD,
    OVERLAY,
    PAINT,
    STACK,
    TERMINAL,
    VIEWER,
    apply,
    build,
    find,
    shown_spaces,
)
from views.overlay import OVERLAYS, close, overlays, show
from views.report import build_said, summary

__all__ = [
    "AREA",
    "CONFIG",
    "LAYOUT",
    "MOD",
    "OVERLAY",
    "OVERLAYS",
    "PAINT",
    "STACK",
    "TERMINAL",
    "VIEWER",
    "Owner",
    "Pane",
    "View",
    "apply",
    "build",
    "build_said",
    "close",
    "collect",
    "find",
    "overlays",
    "read",
    "show",
    "shown_spaces",
    "summary",
]
