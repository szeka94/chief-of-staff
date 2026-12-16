# One view per agent space

The manager's space and each initiative manager's space show one thing at a time, in the same
spot: the chat (or whatever panes the owner declared), the agent's own terminal, or a file an agent
showed on top. A header row above it holds the [Chat | Terminal] switch, so a click (or Ctrl+`)
flips between them and back, without moving anything else on the screen.

## What the owner sees

- **Header row.** The space's name, its agent's state ("needs you" when it waits on the owner), a
  chip for what is on top (with an x to close it), and [Chat | Terminal].
- **Base view.** The panes declared in `[view]`, the chat alone by default. This is what a space
  opens on after a restart.
- **Terminal.** The agent's tab as Herdr draws it: the terminal, and any pane opened beside it
  (Attention's discussion, a viewer). Switching to it puts the keyboard in the agent's terminal.
- **On top.** A file an agent showed (`herdr_open`, `chat.py view --overlay`, the chat's View
  buttons). It stays until someone closes it; then the face it covered is back, unchanged.

The face is remembered per space while the window is open. The terminal comes up by itself when the
agent starts waiting on the owner (a permission prompt, a question in its terminal), and when a pane
is added to its tab (Attention's discussion): both need the terminal in front.

Another tab of the space (a worker's) shows plain Herdr. A space nobody declared a view for (a
worker's space, a shell) is plain Herdr too.

## Declaring a view

In `initiatives/<i>/initiative.toml`, or for the manager in `manager.toml`:

```toml
[view]
front = "chat"              # what a start shows: chat (default) or terminal
panes = ["chat", "board"]   # left to right; default ["chat"]
arrange = "row"             # or "column": stacked top to bottom

[view.board]
mod = "herdr/board"         # a mod folder of the initiative's, or a mod already in Herdr's mods/
width = 360                 # px (height in a column); panes without one share the rest
column = "doing"            # every other key is a prop the mod gets
```

- `chat` and `attention` are shipped panes and need no table. The chat pane is left out while
  chat is off (`[chat] enabled`).
- A mod folder is linked into Herdr's mods/ as `<initiative>-<pane>` (`<i>-board` above), so two
  initiatives can each ship a `board`. A name without a `/` is a mod already linked.
- It is flat on purpose: manager.toml's reader takes no inline tables.
- `cos check` says what each space's view shows, or what is wrong with it. A view with a problem
  is still built, without the panes that have one.

## How it is built

Herdr can show one of several things in one place with a layout `stack`, but a layout belongs to
the window, not to a space. So `core/lib/views/` puts every view in the one layout cos owns
(`attention`, from `attention.py install-layout`): the tab block `main`, where Herdr draws the shown
tab, is wrapped in a column of a header block (the `space-view` mod, `core/herdr/space-view/`) over a
stack. The stack's children are `main` (the terminal face), the overlay (the doc viewer, following
what the header shows on top) and one child per view, holding its base panes.

The header reads the shown space and tab, and runs `layout.select {stack, child}` when they change
or the owner switches. It keeps each space's face in memory; Herdr doesn't save a stack per tab, so
after a restart every space opens on its base view (`front`).

Building the layout doesn't need the agent's tab to exist: the header finds the tab by name (the
manager's is `manager`, hub.py `MANAGER_TAB`; an initiative manager's is its part's `tab`) when it
is shown. Renaming those tabs means changing them together.

What is on top is kept in Herdr's home (`cos-overlays.json`, by space name), so an agent can show a
file while the owner looks at another space: it comes up when the owner opens that space.
`herdr_close` with no tab or pane takes it away. Without a view, `herdr_open` falls back to a pane
zoomed over the tab, and only while the space is on screen.

Agent terminals are never parked, moved or closed by any of this.

## Limits

- Herdr keeps no stack per tab, so the face isn't saved across restarts. The ask upstream: a stack
  node inside a tab's own layout, saved with the tab.
- A mod command (`space-view.sync`) reaches only the copies on screen, and carries no arguments:
  the overlay goes through the file.
