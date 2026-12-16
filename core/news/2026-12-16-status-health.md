---
id: status-health
for: both
restart: true
title: The hub's status shows the stack's health
---
The hub's `status` takes `health: true` (and `lines`, 20 by default) for one initiative. Besides
what runs, it then runs each command part's own read-only checks from `initiative.toml`:
`health` (exit 0 = healthy, its last line shown) and `logs` (its recent lines), and counts the
error lines. A part that runs in a tab and has no `logs` command shows the end of its tab.
Parts with neither are named at the end.

**When to use it:** Whenever you want to know whether the stack works, instead of running the
stack CLI's status or logs commands in a shell. An initiative manager asks for its own
initiative; the manager names one.

**How to start:** After the restart, call `status` with `health: true` (the manager adds
`initiative`). If a part you keep checking by hand has no `health` or `logs` key, propose one:
an initiative manager sends the manager a `report` titled `Proposal: health check for <part>`;
the manager adds it to `initiatives/<i>/initiative.toml` and runs `check`.

**Journal:** `HH:MM [global] news: status with health shows the stack's state`.

An initiative manager restarts itself only at a quiet moment, with no worker waiting and
nothing mid-flight. Journal first, then call the hub's `restart` (or run
`cos restart <your initiative> manager`) as the last thing in your turn and end the turn.

The manager restarts only with the owner's yes. Ask in one line, then journal and call the
hub's `restart` (or run `cos restart --manager`) last in your turn.
