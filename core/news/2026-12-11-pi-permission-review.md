---
id: pi-permission-review
for: both
restart: true
title: Pi permission requests can move up to the owner
---
The hub passes a pi request up when its reviewer is away or has not answered. At the top the owner
sees an Attention item in plain words. Only the panel's click can allow the exact call once.

**When to use it:** when a pi worker's `permission` review arrives, the initiative manager follows
the reviewing section of the `initiative-manager` skill. The manager uses `grant-permission`.
The new `restart_agent` tool is for a changed model, MCP server or extension, not for a rule.

**Daily review (manager only):** to opt in, copy `core/sources/policy_requests.py` into your
`sources/` and set `enabled = True` there. Add a `policy_requests` section to `sources/PLAYBOOK.md`
pointing to `grant-permission`. The source also expires old grants.

**How to start:** the new hub tools need a restart. An initiative manager waits for a quiet
moment (no worker waiting, nothing mid-flight), journals, then runs `cos restart <initiative> manager`
or the hub's `restart` last and ends its turn. The manager asks the owner for a yes first, journals,
then runs `cos restart --manager` or the hub's `restart` last. The tab closes for a few seconds and
comes back on the same conversation.

**Journal:** `HH:MM [global] news: pi-permission-review: <what you did>`.
