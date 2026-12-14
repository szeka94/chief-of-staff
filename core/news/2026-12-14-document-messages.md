---
id: document-messages
for: both
restart: true
title: Messages can point to briefs and reports
---
With `[hub] messages = "both"`, a message can point to an existing brief or report. `status`
lists open tasks until their recipients send reports that point back to the briefs. Mailbox files
are still written, and reports stay quiet.

**When to use it:** When handing off work with a brief, or reporting back on that work.

**How to start:** If Ann enabled the setting, follow `open-agent` for the brief path. Use `send`
with `kind: "task"`, `file: "initiatives/shop/briefs/stock.md"` (relative to the manager home),
a short title and a one-line summary in `body`. To answer, send a `report` back to the sender,
with the report path in `file` and the task's brief path in `re`.

**Journal:** `HH:MM [global] news: <what you did>`.

An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
mid-flight). Journal first, run `cos restart <its initiative> manager` as the last thing in the
turn, then end the turn. The tab reopens on the same conversation.

The manager restarts only with Ann's yes. Ask in one line, journal, then run
`cos restart --manager` last in the turn. The tab closes for a few seconds.
