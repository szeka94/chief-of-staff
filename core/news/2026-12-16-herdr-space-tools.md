---
id: herdr-space-tools
for: both
restart: true
title: Herdr tools for your own space
---
The hub has five new tools for the Herdr window, each acting only in your own space (the one your
terminal is in): `herdr_space` (its tabs and what each pane shows), `herdr_open` (a file in the
doc viewer, your chat or the Attention pane: `viewer`, `here`, `new_tab` or `replace`; with a
view, `viewer` shows it beside your chat until `herdr_close` with nothing named), `herdr_arrange`
(select a tab, zoom a pane, rename a tab), `herdr_close` (a mod pane or a tab of mods; never a
terminal or the owner's chat) and `herdr_shot` (a screenshot, only while your space is on screen).

**When to use it:** whenever the owner asks to see something ("open the PDF here", "in a new
tab"), and to tidy what you opened. Use them instead of `herdr-app do` or `chat.py view` from the
shell. Don't select a tab or open a new one shown unless the owner asked to see it: that moves
their keyboard.

**How to start:** after the restart below, call `herdr_space` for the ids, then `herdr_open`.

**Journal:** `HH:MM [global] news: <what you did>`.

An initiative manager journals first at a quiet moment, then runs `cos restart <its initiative>
manager` (or calls the hub's `restart`) last in its turn and ends the turn. The manager asks the
owner in one line first, journals, then runs `cos restart --manager` (or calls the hub's `restart`)
last in its turn.
