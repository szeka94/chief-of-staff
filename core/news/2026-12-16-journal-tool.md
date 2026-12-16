---
id: journal-tool
for: both
restart: true
title: The hub's journal tool writes and commits a journal line
---
The hub has a `journal` tool. It stamps the time from the clock, appends `HH:MM [tag] text`
under today's heading in your own `journal.md` (adding the heading when it is missing), and
commits the journal together with the files you name in `files`, by explicit path. Whatever
else is staged in the repo stays staged. It never pushes.

**When to use it:** For every journal entry, instead of `date +%H:%M`, `echo >> journal.md`
and a `git commit` of your own. Put the records you changed with the entry (`state.md`,
`TODO.md`, a report) in `files`.

**How to start:** After the restart, call `journal` with `text`; leave `tag` out for your
default (`global` for the manager, your initiative for an initiative manager). If the result
says "not committed", read why and commit by hand as the `records` skill says.

**Journal:** `HH:MM [global] news: journal lines go through the hub's journal tool` (with
the tool).

An initiative manager restarts itself only at a quiet moment, with no worker waiting and
nothing mid-flight. Journal first, then call the hub's `restart` (or run
`cos restart <your initiative> manager`) as the last thing in your turn and end the turn.

The manager restarts only with the owner's yes. Ask in one line, then journal and call the
hub's `restart` (or run `cos restart --manager`) last in your turn.
