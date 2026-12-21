---
id: harness-kept
for: both
title: A requested harness is kept, and a failed one waits for direction
---
When the owner asks for a worker on a particular harness (`claude`, `pi` or `codex`), that choice
now travels with the work: pass it on when you route the work to an initiative manager, and open
the worker with it. If that harness fails to start, report why and wait for the owner (or whoever
asked) to say what to do; don't switch to another harness on your own. Starting a project's
services is the hub's `start` with no `words`, then `status` with `health` on.

**When to use it:** whenever you open a worker or route work that named a harness.

**How to start:** nothing to run; the `open-agent` and `route-work` skills say the same.

**Journal:** `HH:MM [global] news: harness choice kept`.
