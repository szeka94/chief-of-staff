---
id: hub-resume
for: both
restart: true
title: Hub workers can reopen a closed conversation
---
`list_agents` and an initiative's detailed `status` show session ids when known. `close_agent`
returns the session id and saves the worker's tab and working folder. A closed Claude Code or
pi worker can reopen on that conversation without getting the brief again.

**When to use it:** Pick up work that needs the context of a closed worker. Close an idle worker
that is alone in its tab before resuming it.

**How to start:** Note the session id returned by `close_agent`. Call `open_agent` with
`initiative`, `tab` and `resume` set to that session id. Omit `task` and `folder`. Use the same
harness as before; pass `harness` if the initiative's default differs.

**Journal:** `HH:MM [global] news: use close_agent and open_agent to resume workers`.

An initiative manager restarts itself at a quiet moment, with nothing mid-flight and no worker
waiting. Journal first, then run `cos restart <its initiative> manager` (or call `restart`) last
in the turn, and end the turn. The manager asks the owner first; after a yes, journal and run
`cos restart --manager` (or call `restart`) last in the turn, then end it.
