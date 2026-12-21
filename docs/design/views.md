# Native manager tabs

The manager and each initiative manager have a terminal tab. Chat opens a companion tab in
the same space. Select Chat or Terminal in the pane header, or press Ctrl+` to switch.
Each tab keeps its own split tree. A split goes into the tab you are looking at, and Herdr
handles focus, navigation, resizing and closing panes in that tree.

A nested shell can keep running in either tab while the other one is visible. Herdr keeps the
selected tab when you return to the space.

## One chat

Every view's space has exactly one Chat tab for its manager, always: after a start or a restart
of its manager, a window restart, a toggle, a new install. The header mod
(`core/herdr/space-view`) is the one place that opens it and pairs it with the agent's tab:

- **Found where it is.** The chat is the chat pane outside the agent's tab, in the space. The
  pair the header saves (`space-view.pair.<agent tab id>` in Herdr's shared state: the Chat tab and
  its pane) only says which one, when a space somehow has two. A restart gives the agent a new tab,
  and a restored window can give a pane a new id; either way the chat that is there is adopted and
  the pair saved again. No second tab opens.
- **Opened only when there is none.** Each sync (every two seconds, and when asked) the leading
  header looks at every view's space. A space with no chat pane gets one Chat tab, in the
  background (in front when the owner asked for the chat), once: it is asked for again only if it
  hasn't appeared in ten seconds. A space with two tabs named as the agent's opens nothing.
- **Asked at every start.** `cos run`/`cos restart` of a manager and `cos views --build` (which
  `bin/manager` and an install run) send `space-view.sync`, so the chat is looked at at once.
  Nothing else opens a Chat tab.
- **Pairs of tabs that are gone** are dropped, once a window, after every machine's layout loaded.
- **The agent's tab is never touched**: not closed, settled, parked or renamed. Its terminal stays
  where `cos restart`, the hub's typed delivery, `read_agent`, Discuss and `herdr_space` find it
  (by tab name, id and labels). A tab bar may hide the agent's tab while its pair resolves.
- **Repair.** `cos views --chats` says each space's chats, from the layout document's props (`thread`,
  `nativeManager`), and what `--fix` would do: keep the paired one (else the first), close an extra
  chat's tab when it holds no terminal, else only that chat pane, and ask the header for a missing
  one. A terminal is never closed. Without `--fix` it changes nothing.

The view's configured side panes and file viewer are visible alongside either tab. Unrelated
tabs in the same space keep their usual layout. If the manager becomes blocked while you
are looking at its Chat tab, the switch shows the terminal with the prompt.

## Same panes in both faces

Panes opened beside the conversation (a project's panes, the file viewer, the TODO pane, an
Attention pane) are panes of whichever tab they were opened in. They belong beside both faces, so
they go with the face: whenever the agent's tab or its Chat tab is shown, however it came up (the
switch, Ctrl+`, a click on the tab, a blocked agent), the leading header has the other tab's side
panes carried into it (`core/lib/views/carry.py`, run as `core/bin/carry-panes.py`).

- **What moves**: every part of the tab made only of mod panes, the chat excepted. Terminals and
  chats never move, so the agent's terminal stays where everything finds it, and a shell split
  beside it stays with it.
- **How it lands**: each part where it was beside the conversation (right of it, under it), at the
  share it had, with the tab's own tree in the conversation's place. Pane ids stay. Carrying them
  back puts them where they were. Panes already in the tab shown stay too.
- **One change of Herdr's layout document**, written only over the version read (doc.set); a
  document changed meanwhile is read again, up to five times. A failure is logged and tried again
  after ten seconds.
- **Zoom goes along**: a tab zoomed over its conversation (a hidden side column) gives the other
  tab the same zoom, and an unzoomed one ends it there.
- **Not while Attention's Discuss is on**: a tab holding a terminal Discuss moved in keeps its
  panes, beside that discussion. Panes the leader carries into the agent's tab don't count as
  Discuss bringing the terminal up.

## Status

Built. Native manager tabs replace the layout `stack` the first views build used: Chat and the
terminal are Herdr tabs of their own, one Chat tab a manager ("One chat"), with the side panes
carried to the face shown ("Same panes in both faces"). The header still reads an older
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
