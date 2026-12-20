---
id: context-tool
for: both
restart: true
title: Your full startup context comes from the hub's context tool
---
Claude Code shows only the first 4096 characters of the hub's instructions, so until now your
charter, playbook, startup procedure and state were cut off at startup. The hub's instructions now
carry a short card (what the project is, which file is your playbook, where the state is), and
the new `context` tool returns the whole text, in parts when it is long. `read_agent` now also shows
the hub messages an agent got, marked `Hub:` (or `Hub (mid-turn):` when one came in while it
worked).

**When to use it:** at every startup and after every compaction, before you read the rest of your
records. Your playbook is `playbook.md`; `sources/PLAYBOOK.md` is the signal playbook, what each
signal kind means.

**How to start:** after the restart below, call the hub's `context` tool, and again with `part` when
the reply says there is more. Until then, run `cos context` from your home.

**Journal:** `HH:MM [global] news: startup context from the hub's context tool`.

An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
mid-flight): it journals first, then runs `cos restart <its initiative> manager` from its shell (or
the hub's `restart`) as the last thing in its turn, and ends the turn. Its tab closes and opens
again on the same conversation, a few seconds later. The manager restarts only after the owner
says yes (its tab closes for a few seconds): it asks in one line, journals, then runs
`cos restart --manager` (or the hub's `restart`) last in its turn.
