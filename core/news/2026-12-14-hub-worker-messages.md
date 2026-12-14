---
id: hub-worker-messages
for: both
restart: true
title: Workers can message the manager directly
---
A worker can send a message to the manager, even when someone else opened it. Its initiative
manager gets an FYI copy if it is running. If it is down, the hub tells the worker that no copy
was sent and does not start the initiative manager.

**When to use it:** A worker can reach the manager when it needs the manager's attention. The
manager answers through the initiative manager when it is running, and directly otherwise. An
FYI copy is for awareness, not a second request to act.

**How to start:** The worker calls `send` with `to: "manager"` and the message in `body`. The
manager follows the reply line in the message.

**Journal:** `HH:MM [global] news: workers can message the manager; reply through the initiative manager when it is running`.

An initiative manager restarts itself at a quiet moment, with nothing mid-flight and no worker
waiting. Journal first, then run `cos restart <its initiative> manager` (or call `restart`) last
in the turn, and end the turn. The manager asks the owner first; after a yes, journal and run
`cos restart --manager` (or call `restart`) last in the turn, then end it.
