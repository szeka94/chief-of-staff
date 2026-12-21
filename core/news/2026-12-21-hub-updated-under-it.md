---
id: hub-updated-under-it
for: both
restart: true
title: A hub updated under it refuses its tools until it reconnects
---
When the framework's code changes on disk while your hub runs (a pull, an install), the hub refuses
every tool call with "The framework was updated under this hub … Reconnect it: /mcp, pick cos, then
Reconnect". Before, it ran a mix of old and new code and failed with an ImportError. `cos
hub-check` and `cos status` flag such a manager ("updated under it") and raise the same Attention
item as a hub that is gone, closed by itself once the hub runs the new code.

**When to use it:** a hub tool answers with that refusal, or (a hub started before this) with an
ImportError right after an update.

**How to start:** don't retry the tool. Only the owner can reconnect it: in your tab, /mcp, pick cos,
then Reconnect; the conversation stays. Until then use `cos` from the shell for status, and say in
your next report that your hub needs reconnecting.

**Journal:** `HH:MM [global] news: read about a hub updated under it`.
