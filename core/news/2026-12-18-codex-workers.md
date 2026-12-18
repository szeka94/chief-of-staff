---
id: codex-workers
for: both
restart: true
title: Open a Codex worker in Herdr
---
The hub's `open_agent` accepts `harness` values `codex`, `claude` and `pi`. Leaving it out
keeps the initiative default. An initiative manager can open workers in its own initiative.

**When to use it:** When the owner asks for a Codex worker. Check that the task can run
without the initiative's Claude launcher or pi policy.

**How to start:** After the hub restarts, pass the initiative, tab, task and `harness` set
to `codex`. The signed-in Codex CLI needs to be on PATH. Use the returned id to follow
the worker with `read_agent`. If a login or folder decision is pending, point the owner
to the tab. Keep the requested harness when delegating.

**Journal:** `HH:MM [global] news: Codex workers available`.
