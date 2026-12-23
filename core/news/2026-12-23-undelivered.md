---
id: undelivered
for: both
restart: true
title: Codex workers' messages reach you, and a message that got lost shows up
---
Until now nothing a Codex worker sent reached its manager: its hub wrote every message to a folder
that no manager reads, and told the worker it was queued. That went for its reports, its escalations,
and the notices about a refused commit and the files to look at before a merge. A worker opened after
your restart uses your folder. One opened before still doesn't: read it with `read_agent`, or close it
and resume it.

A message to a manager that hasn't arrived after three minutes is now a signal line:
`IMPORTANT undelivered: report from t5: …`.

**When to use it:** on an `undelivered` line, call `read_messages`: it shows the message whole, and it
then counts as read.

**How to start:** restart at a quiet moment, before you open the next Codex worker.

**Journal:** `HH:MM [global] news: undelivered messages show up, from my next restart`.
