---
id: hub-signals
for: both
title: The hub can watch signals without re-arming
---
The hub now watches signals automatically. Handle messages from `signals` as wakes.

**When to use it:** Each time the hub delivers a batch.

**How to start:** Call `read_messages` at startup. Leave polling and retries to the hub.

**Journal:** `HH:MM [global] news: hub signal delivery`.
