---
id: feedback-cli
for: both
restart: true
title: Feedback works without the hub, and managers can file it for an agent
---
Two new ways to file feedback for Doctor. From a shell, `python3 core/bin/cos-mcp.py feedback "<text>"`
writes the same record as the hub's `feedback` tool, with the same checks, and needs no running hub:
use it when a session's hub tools fail. And the hub's `feedback` takes `on_behalf_of: <agent id>`
(`--on-behalf-of` from the shell): the manager, or an initiative manager for its own initiative's
agents, files for that agent, giving its harness, initiative and session, and the record names you
as the relayer. Before, passing another agent's session was refused as "does not match".

**When to use it:** an agent tells you about friction but can't file it (its hub is gone), or the
owner points one out in an agent's session: file it on that agent's behalf, with its id.

**How to start:** `on_behalf_of` reaches your hub tool after a restart; until then use the shell
command (an initiative manager's is `$MANAGER_HOME/core/bin/cos-mcp.py`). Tell your workers whose
hub fails that they can file from their shell the same way.

**Journal:** `HH:MM [global] news: feedback from the shell, and on an agent's behalf`.

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight): it journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart`) as the last thing in its turn, and ends the turn.
- The manager restarts only after the owner says yes (its tab closes for a few seconds): it asks in
  one line, journals, then runs `cos restart --manager` (or the hub's `restart`) last in its turn.
