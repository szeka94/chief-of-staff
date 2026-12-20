# Native manager tabs

The manager and each initiative manager have a terminal tab. Chat opens a companion tab in
the same space. Select Chat or Terminal in the pane header, or press Ctrl+` to switch.
Each tab keeps its own split tree. A split goes into the tab you are looking at, and Herdr
handles focus, navigation, resizing and closing panes in that tree.

The Chat tab is created when first needed. With `front = "chat"`, opening a manager space
for the first time opens Chat if the agent is available and the space has no paired Chat tab.
Herdr keeps the selected tab when you return to the space. The pairing uses tab and pane IDs.
A nested shell can keep running in either tab while the other one is visible.

The view's configured side panes and file viewer are visible alongside either tab. Unrelated
tabs in the same space keep their usual layout. If the manager becomes blocked while you
are looking at its Chat tab, the switch shows the terminal with the prompt.

## Status

Built. Native manager tabs replace the layout `stack` the first views build used: Chat and the
terminal are Herdr tabs of their own, paired by tab and pane IDs. The header still reads an older
stack layout until its first rebuild. Tested under Node stand-ins for Herdr
(`core/tests/test_space_view.py`, `core/tests/test_views.py`).

## Declaring a view

In `initiatives/<i>/initiative.toml`, or for the manager in `manager.toml`:

```toml
[view]
front = "chat"         # what the slot shows after a start: chat (default) or terminal
side = ["board"]       # panes beside the slot, left to right; default none

[view.board]
mod = "herdr/board"    # a mod folder of the initiative's, or a mod already in Herdr's mods/
width = 360            # px (default 360)
column = "doing"       # every other key is a prop the mod gets
```

- `attention` is a shipped side pane and needs no table.
- With chat off (`[chat] enabled`), the slot shows Claude Code only, and a space with no side pane
  has no view.
- A mod folder is linked into Herdr's mods/ as `<initiative>-<pane>` (`<i>-board` above), so two
  initiatives can each ship a `board`. A name without a `/` is a mod already linked.
- It is flat on purpose: manager.toml's reader takes no inline tables.
- `cos check` and `cos views` say what each space's view shows, or what is wrong with it. A view
  with a problem is still built, without the panes that have one.
- A start builds every view: `cos run` once a manager's or an initiative manager's tab runs (a tab
  whose program never runs builds nothing, and says so), `bin/manager` once it has started or shown
  the manager. Herdr follows the rewritten layout by itself. A failure is said, and the agent runs
  either way. The header opens the companion tab when needed.
- `cos views --build` does the same by hand, after a change to a `[view]`. The first build keeps
  the layout as it was beside it (`attention.json.before-views`), to go back to.

## Layout upgrades

The builder keeps Herdr's active tab block and places the configured side panes and file
viewer beside it. Rebuilding an older layout removes the chat stack and its mirrored
terminal blocks. Existing terminal panes remain in their native tabs. The header supports
the older stack until the first rebuild. Run `cos views --build` to rebuild immediately.
