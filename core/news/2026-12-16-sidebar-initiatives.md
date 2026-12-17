---
id: sidebar-initiatives
for: both
title: The window's sidebar shows the manager apart and the initiatives; the Agents list is gone
---
The Herdr window's sidebar now has a **Manager** block at the top (the manager, its status, a
click to its tab; Start manager when it has gone), then **Initiatives**: every space but the
manager's, with a ticket run's space indented under its initiative and "needs you" on a space
where an agent waits on the owner, then Attention. The **Agents list is gone** (drag to reorder
spaces isn't there yet). The manager chip at the right end of the top bar stays.

So the owner no longer sees an agent "blocked" in a list. What needs them reaches them through
Attention. New: an agent's hub raises an item by itself when its agent has stood at a dialog in
its terminal for a minute (a question, or a permission prompt no relay rule sends): "<agent> is
waiting on you in its terminal", keyed per agent, its screen in the body. It goes once the agent
moves on; Discuss shows the terminal below it; answering or dropping it tells nobody.

**What changes for you:** when the owner must run something or decide, raise it (or use
`command-for-owner`) as before: don't count on them spotting a blocked tab. Don't raise your own
item for a dialog your terminal is showing: the hub does it. `cos spaces` says which initiative
each space belongs to.

**How to start:** nothing to do for you. The owner is asked once to run `install-mod` and
`install-layout` (the launcher runs both on its next start).

**Journal:** `HH:MM [global] news: <what you did>`.
