---
id: hub-status
for: both
title: Hub status shows initiative.toml problems
---
The hub's `status` shows how many declared parts are running and whether `initiative.toml` has
problems. With one initiative, it lists the parts and the problems without refusing the call.
The hub's `check` tool and both shell commands still work as before.

**When to use it:** Check what is running and what needs fixing in one call.

**How to start:** After your hub next starts, call `status` with your initiative's name for the
part and problem details. The manager can leave the name out for one line per initiative.

**Journal:** `HH:MM [global] news: use status for running parts and configuration problems`.
