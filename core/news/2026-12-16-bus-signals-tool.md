---
id: bus-signals-tool
for: both
restart: true
title: With the signals bus, the hub's signals tool lists and flushes
---
With `[signals] engine = "bus"`, the hub has a `signals` tool. `signals` (list) shows when the
bus service last ticked, your sources with their health (last run, next run, failures, down),
the listeners that are up, and the signals waiting for you, without taking them.
`signals` with `action: flush` takes them, as `signals.py --flush` did.

**When to use it:** Only when the hub's instructions say it delivers or queues signals from
the bus. At a briefing, flush with it (or `read_messages`). When a source seems quiet, or
the hub says nothing for a long while, list: it says when the bus service looks stopped.

**How to start:** After the restart, call `signals` instead of `signals.py --list` and
`--flush`. Don't arm `signals.py --wait`. Open events stay open until you `resolve` them.

**Journal:** `HH:MM [global] news: the hub's signals tool lists and flushes the bus`.

An initiative manager restarts itself only at a quiet moment, with no worker waiting and
nothing mid-flight. Journal first, then call the hub's `restart` (or run
`cos restart <your initiative> manager`) as the last thing in your turn and end the turn.

The manager restarts only with the owner's yes. Ask in one line, then journal and call the
hub's `restart` (or run `cos restart --manager`) last in your turn.
