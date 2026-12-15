---
id: bus-connector
for: both
restart: true
title: The hub can deliver signals from the bus
---
When the manager home uses `[signals] engine = "bus"`, the hub delivers signals without a
watch to arm. `read_messages` brings in waiting bus work, shows your open events until you
resolve them, and still shows mailbox files.

**When to use it:** Only with the bus engine. Leave the classic watch as it is otherwise.

**How to start:** After the restart, don't start or re-arm `signals.py --wait`. Call
`resolve` with the event id and `handled` when done, `delegated` while a worker handles it
and you stay its owner, or `passed` to ask the next owner to take it. Add a short note for
`handled` and `passed`. An event passed by its last owner goes to Attention. FYI signals
and briefing entries don't need a resolution.

**Journal:** `HH:MM [global] news: signals now come through the bus connector`.

An initiative manager restarts itself only at a quiet moment, with no worker waiting and
nothing mid-flight. Journal first, then run `cos restart <your initiative> manager` as the
last thing in your turn and end the turn.

The manager restarts only with the owner's yes. Ask in one line, then journal and run
`cos restart --manager` last in your turn.
