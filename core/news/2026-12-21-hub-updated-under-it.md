---
id: hub-updated-under-it
for: both
restart: true
title: A hub updated under it keeps what it loaded and refuses new code
---
When the framework's code changes on disk while your hub runs (a pull, an install), the hub keeps
using the code it already loaded, so most tools keep working. It refuses to load any framework
module it hadn't loaded yet, rather than mix old and new code: a tool that needs one answers "The cos
framework was updated under this hub, so it won't load … To fix: …" instead of an ImportError. New
tools from the update appear only after a restart. `cos hub-check` and `cos status` flag such a
manager ("updated under it"). An initiative manager is told through the hub, once per update
("your hub was updated under it: restart yourself at a quiet moment"); nothing reaches the owner.
Only the manager's own hub, which the owner reconnects, gets an Attention item, which closes once
the hub runs the new code.

**When to use it:** the hub tells you so, a hub tool answers with that refusal, `cos status` says
"updated under it" for you, or (a hub started before this) a tool fails with an ImportError right
after an update.

**How to start:** an initiative manager restarts itself at a quiet moment: journal first, then run
`cos restart <initiative> manager` from your shell as the last thing in your turn. The manager and a
worker can't reconnect themselves: ask the owner to type /mcp in your tab, pick cos, then Reconnect
(the conversation stays). Don't retry a refused tool before that.

**Journal:** `HH:MM [global] news: read about a hub updated under it`.
