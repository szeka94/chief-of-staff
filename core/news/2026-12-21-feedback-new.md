---
id: feedback-new
for: both
restart: true
title: New feedback now wakes you as a feedback_new line, to act on the same hour
---
Feedback an agent files (`feedback`, or `cos-mcp.py feedback` from a shell) used to go only to the
private history for Doctor; nobody was told. Feedback is usually the owner speaking through an
agent. Now the `feedback_new` source sends one important line per new record, with the id, the
agent, its role and initiative, and the words cut to one line. The manager gets every record; an
initiative manager gets its own initiative's agents'. Nobody gets a record it filed itself. Doctor
still investigates every record.

**When to use it:** on each `feedback_new` line. Read the whole text (the record file at the end of
the line) when the line cut it. Manager: act on it or route it (a task with the id); when the line
says the initiative's manager has it too, leave the fix to that one unless it isn't running, and
check it was handled. Tell the owner in one line what they said and what is being done. Initiative
manager: act on it within your initiative, or `send` it to the manager when it isn't yours to fix,
and tell the manager what you did.

**How to start:** the manager adds the `feedback_new` section from `core/templates/PLAYBOOK.md` to
its own `sources/PLAYBOOK.md` (with `{{owner}}` replaced by the owner's name) and commits it; an
initiative manager reads that same playbook. The source runs in the hub's signal watch, which loads
its sources when the hub starts, so it runs only after a restart (below). Until then, nothing is
lost: the first poll after the restart passes on the last hour's records, and anything older is in
`feedback_history` (manager).

**Journal:** `HH:MM [global] news: feedback_new lines` (an initiative manager: `[<initiative>]`).

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight): it journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart`) as the last thing in its turn, and ends the turn. Its tab closes and
  opens again on the same conversation, a few seconds later.
- The manager restarts only after the owner says yes (its tab closes for a few seconds): it asks in
  one line, journals, then runs `cos restart --manager` (or the hub's `restart`) last in its turn.
