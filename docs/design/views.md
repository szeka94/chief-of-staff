# One view per agent space

The manager's space and each initiative manager's show their agent in one slot: the chat, or Claude
Code as it runs. [Chat | Terminal] in the header row switches between them (Ctrl+` too). Nothing
else on the screen moves: the panes beside the slot, and the viewer where an agent shows a file,
stay as they are in both faces.

## Status

Built in the views PR, on Herdr app 0.1.21. The slot is a layout `stack`, because Herdr has no pane
that can show a terminal or a mod in turn (see Limits). The face is kept while the window is open,
not across restarts.

## What the owner sees

- **The slot.** The chat, or Claude Code as Herdr draws the agent's tab (its terminal, and any pane
  split beside it inside that tab). Under the hood the agent's tab keeps one pane, its terminal: the
  chat is not a pane, so nothing is zoomed, parked or closed to switch.
- **A split.** A terminal pane split into the agent's tab, by hand or by a key, in either face, keeps
  the face. It is part of the view: Claude Code's face shows it as Herdr lays out the tab, and the
  chat face shows it beside the chat, with its own pane row (name, folder, split, close). Closing it
  leaves the view as it was.
- **The same window in both faces.** Every pane in the chat face (the chat, each pane beside it)
  and the viewer is framed and spaced as Herdr frames the tab's panes: Settings > Look > Pane gaps
  decides the gap, the border and the round corners in both faces. The chat's own header, the one
  with the switch, sits over the chat only, as the agent's row sits over its own pane in Claude
  Code's face.
- **One header.** The same 32 px row over Claude Code and over the chat: the agent's name, its
  status ("Needs you" when it waits on the owner), and [Chat | Terminal] at the right end. Over the
  chat it also has the team button. The viewer has the same row, with the file's name and an x.
- **Side panes.** The panes declared in `[view]`, beside the slot, in both faces.
- **The viewer.** A file an agent showed (`herdr_open`, `chat.py view --overlay`, the chat's View
  buttons), beside the slot until its x closes it.

The face is remembered per space while the window is open; after a restart every space starts on its
`front`. Claude Code comes up by itself when the agent starts waiting on the owner (a permission
prompt, a question in its terminal), and when a mod pane is added to its tab (Attention's
discussion): both need the terminal in front. A terminal pane added to its tab doesn't (see A split).

Another tab of the space (a worker's) shows plain Herdr, without the side panes or the viewer. A
space nobody declared a view for (a worker's space, a shell) is plain Herdr too.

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
  either way. Starts no longer dock a chat tab or pane.
- `cos views --build` does the same by hand, after a change to a `[view]`. The first build keeps
  the layout as it was beside it (`attention.json.before-views`), to go back to.

## How it is built

A layout belongs to the window, not to a space, so `core/lib/views/` puts every view in the one
layout cos owns (`attention`, from `attention.py install-layout`). Its tab block `main`, where Herdr
draws the shown tab, becomes a row:

- the slot: a stack whose children are `main` itself and, for each view, a row (`<child>-body`)
  whose first column (`<child>-main`) is the chat under its header;
- each view's side panes, hidden but for the shown space's;
- the viewer: a header over the doc viewer, hidden until there is something to show.

Every header is the `space-view` mod (`core/herdr/space-view/`), the tab block's pane headers too:
on the agent's own pane it draws the agent's row, on any other pane a plain pane header. One copy
leads at a time, the one on screen in the slot. It runs `layout.select` on the slot and `layout.show`
/ `layout.hide` on the side panes and the viewer as the shown space and tab change, and it takes the
mod's commands (toggle, chat, terminal, close, sync). The views reach the mod through
`cos-views.json` in Herdr's home, which the build writes beside the layout.

The panes split into the agent's tab are shown beside the chat by the header that leads: for the
shown space it lists the tab's terminal panes but the agent's own, and when the chat's row doesn't
hold exactly those, it puts one column per pane there (`<child>-pane-<terminal>`: a `space-view`
pane row over a `{terminal}` block) with `layout.set`, sent through the CLI (`herdr-app do`, the
window's home named): a mod's `run()` refuses an argument nested more than 16 levels, and the
owner's whole layout is deeper than that, so from `run()` the set never happened, with only a line in
the window's log (which a window started from the desktop sends nowhere). Herdr takes a
`{terminal}` block away itself when its terminal ends; the next look takes away what is left. A
build keeps those columns. The `layout.set` tree keeps the stack's `active` as `layout()` reports
it. If a re-lay (that set landing late, a build, Herdr dropping a block) puts the slot back on
another child, the leader selects the face again. It does that after each command and each 2 s
poll, not only when it is drawn again: an idle copy isn't redrawn.

Building doesn't need the agent's tab to exist: the header finds the tab by name (the manager's is
`manager`, hub.py `MANAGER_TAB`; an initiative manager's is its part's `tab`) when it is shown.
Renaming those tabs means changing them together.

What each viewer shows is kept in Herdr's home (`cos-overlays.json`, by space name), so an agent can
show a file while the owner looks at another space: it comes up when the owner opens that space.
`herdr_close` with no tab or pane closes it. The viewer is a layout node, never a pane, so closing it
leaves no pane id behind. Without a view, `herdr_open` splits the viewer beside the agent in its
tab, only while the space is on screen, and nothing is zoomed.

The frames come from the tab block's pane style as the layout's options set it (`look()` in
`views/layout.py`, the options from `settings.json`'s `layouts.attention`): each pane's background,
border, focus line and corner radius go on each column (`PAINT`), the gap and the desk colour on the
rows that hold them (`<child>-body`, and the area beside the slot). The header mod gives a pane it
adopts the chat column's frame. A change to Pane gaps reaches the chat face at the next views
build (a manager start, or `cos views --build`).

Agent terminals are never parked, moved or closed by any of this.

## Limits

- Herdr has no pane that shows a terminal or a mod in turn. `terminal.show` into a mod pane answers
  ok but draws nothing, and parking the terminal first turns its core keep off and drops its space
  and tab labels (tried on Herdr 0.1.21 with a scratch terminal). So the slot is a window-wide
  layout stack. A terminal pane split into the agent's tab is shown in the chat face as a layout
  block of its terminal. A mod pane can't be shown like that, so a mod pane brings Claude Code up.
  The ask upstream: a pane that shows a terminal or a mod, switchable and saved with the tab.
- A focused `{terminal}` block isn't a pane: with one of those split panes focused in the chat face,
  the split key does nothing ("a terminal layout block is focused, not a pane"). Its row's split and
  close buttons work. Asked upstream.
- Herdr redraws the agent's tab's split panes its own way in Claude Code's face, and the chat face
  lines them up left to right beside the chat.
- A layout node's focus line shows only when a tab pane inside it has the keyboard. So in the chat
  face no frame turns accent: the chat is a mod, and a pane beside it is a `{terminal}` block (its
  cursor shows it has the keyboard).
- Herdr keeps no stack per tab, so the face isn't saved across restarts.
- A mod command (`space-view.sync`) reaches only the copies on screen, and carries no arguments:
  the viewer's file goes through `cos-overlays.json`.
