---
id: durable-messages
for: both
title: Messages can wait for a session to return
---
When Ann enables `[hub] messages = "both"` in the manager's `manager.toml`, messages for
known recipients wait even when their session is down. Unread messages go in before waiting
signals on return. Reports stay quiet, and mailbox files are still written.

**When to use it:** Use `status` to see waiting message counts. Use `read_messages` for unread
messages, including reports, as well as the newest mailbox entries. An undelivered message to
a worker that did not return is reported to the manager and its sender.

**How to start:** If Ann enabled the setting, use a hub session started with that setting.
Call `send` as before; for a closed worker, use the session id from `close_agent`.

**Journal:** `HH:MM [global] news: <what you did>`.
