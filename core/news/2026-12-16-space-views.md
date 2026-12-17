---
id: space-views
for: both
restart: false
title: One view per agent space: the chat and Claude Code in one slot
---
With chat on, your space shows one view: your chat and your Claude Code terminal take turns in the
same spot (the owner switches with Chat | Terminal or Ctrl+`), with any side panes your
`[view]` declares beside it, and a viewer for the files you show. `cos run` and `bin/manager` build
the views when a manager starts; `cos views` says what each space's view shows, and `cos views
--build` builds them after you change a `[view]`.

**What changes for you:** the chat is no longer a tab or a pane docked beside your terminal: don't
run `chat.py dock` for it. `herdr_open` with `viewer` (its default) puts a file in your viewer,
beside your chat in both faces; `herdr_close` with nothing named closes it. A terminal split into
your agent's tab (the split key, or a pane's split button) keeps the face you are on: in the chat
face it shows beside the chat, with its own header, until you close it. Both faces frame and space
each pane the same way (your Pane gaps setting), with the Chat | Terminal switch on the agent's own
header.

**How to start:** nothing to do. To give your space side panes, add a `[view]` to your
`initiative.toml` (docs/design/views.md), run `cos check`, then `cos views --build`.

**Journal:** `HH:MM [global] news: <what you did>`.
