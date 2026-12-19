---
id: manager-context
for: both
title: Project playbooks and queued signals
---
The hub now supplies manager context and delivers signal batches. Use `read_messages` at
startup and after compaction. Leave polling to the hub. Record project procedures in
`playbook.md` and customize shared skills under `skills/` as described in GUIDE section 10.

**When to use it:** Each startup and after changes to local procedures.

**How to start:** Run `cos context` from your home to inspect the effective instructions.
An existing session picks up the new hub at its next restart.

**Journal:** `HH:MM [global] news: manager context and signal delivery`.
