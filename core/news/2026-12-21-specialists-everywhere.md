---
id: specialists-everywhere
for: both
restart: true
title: An approved specialist class works in every initiative; open_agent can make the job
---
The owner's approval of a specialist class now covers every initiative and the owner. A home can
use the class as soon as it has what the class asks for (its interface files and required MCP
bindings) and the class's check passes there. The owner clicks again for one home only when that
home's interface binds an MCP slot to one of its own servers. `open_agent(initiative,
specialist=<class>)` no longer needs a prepared job: given a `task` and no `job`, it makes the job
with your task as its brief, and the specialist asks for its declared inputs.

**When to use it:** whenever a specialist would help, in any initiative, without asking the
manager to onboard it there first. A class's `[interface] setup` names the skill of its own that
writes a home's interface.

**How to start:** an initiative manager reads `.claude/skills/initiative-manager/SPECIALISTS.md`
(under `$MANAGER_HOME`) and the manager reads section 17 of `docs/GUIDE.md` and its
`onboard-specialist` skill (copy `core/templates/onboard-specialist/SKILL.md` over it). A refused
`open_agent` names what the home is missing. You have the new `open_agent` after `cos restart`.

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight): it journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart`) as the last thing in its turn, and ends the turn.
- The manager restarts only after the owner says yes (its tab closes for a few seconds): it asks
  in one line, journals, then runs `cos restart --manager` (or the hub's `restart`) last in its
  turn.

**Journal:** `HH:MM [global] news: read that approved specialists work in every initiative`.
