---
id: status-space
for: both
restart: true
title: The hub's status says what runs where in an initiative's spaces
---
The hub's `status` for one initiative now ends with its Herdr spaces: its own, and any ticket
run's or worktree's space the hub counts as its. One line per pane, by tab: an agent's role
(initiative manager, worker, ticket run), its status and for how long ("needs you" when it waits
on a prompt) and its session id; a shell's folder and what runs in front of it, or "at prompt";
a viewer's file. Terminal ids are shown, for `read_agent`, `close_agent` and `send`. Without an
initiative, each line adds a count: `space: 3 tabs, 1 needs you`.

**When to use it:** Before a stop, a restart or a cleanup (closing tabs, removing a worktree),
look at what runs there: a shell running a dev server, a worker that needs the owner, a ticket
run on the worktree you meant to remove. An initiative manager asks for its own initiative; the
manager names one.

**How to start:** After the restart, call `status` (the manager adds `initiative`). If Herdr is
down or slow the section says `space: unknown (…)` and the rest of status still answers.

**Journal:** `HH:MM [global] news: status shows what runs where in a space`.

An initiative manager restarts itself only at a quiet moment, with no worker waiting and
nothing mid-flight. Journal first, then call the hub's `restart` (or run
`cos restart <your initiative> manager`) as the last thing in your turn and end the turn.

The manager restarts only with the owner's yes. Ask in one line, then journal and call the
hub's `restart` (or run `cos restart --manager`) last in your turn.
