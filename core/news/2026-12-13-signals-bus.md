---
id: signals-bus
for: both
restart: false
title: With the signals bus on, use the hub instead of arming the watch
---
The signals bus routes events through the manager's tree. The hub delivers them and keeps
owned events open until you resolve them or they pass on.

**When to use it:** Only if the hub's instructions say it delivers or queues signals from
the bus. Otherwise keep using the watch as before.

**How to start:** Read the bus instructions for [signals](../../.claude/skills/signals/BUS.md)
and [session-start](../../.claude/skills/session-start/BUS.md); initiative managers also read
[initiative-manager](../../.claude/skills/initiative-manager/BUS.md). Do not arm or re-arm
`signals.py --wait`. Use `read_messages` for waiting work and `resolve` for owned events.
Initiative managers use `send` to ask the manager for tree or listener changes.
See GUIDE section 8, “With the bus”.

**Journal when using the bus:** `HH:MM [global] news: using the hub for bus signals`.
