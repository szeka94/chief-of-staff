---
id: mailbox-retirement
for: both
restart: true
title: Hub messages can replace the mailboxes
---
Mailbox mode is still the default. When the owner enables `[hub] messages = "log"` in the
portfolio manager's `manager.toml`, the hub stops writing inbox and outbox files. The first
hub to start imports undelivered entries as pointers without moving or deleting files.

**When to use it:** In log mode, send tasks and reports as hub messages pointing at briefs and
reports. A `decision` still goes to Attention. A `report` stays quiet; use `read_messages` at
the briefing. Use `cos check` from the shell, not the hub, to check `initiative.toml`.

**How to start:** Leave the default alone unless the owner says yes. Before switching, review
local `mission.md`, `sources/PLAYBOOK.md`, and overrides for mailbox instructions. Propose the
needed changes, using the initiative mission and playbook in `core/templates/` as examples.
Keep all existing records. Once switched, load the `open-agent` or `initiative-manager`
skill and follow its log-mode steps. Give `send` the document in `file`, a short title and a
one-line summary in `body`. On a report answering a task, put the original brief path in `re`.

**Journal:** `HH:MM [global] news: <what you did>`.

Restart only when switching. An initiative manager journals first at a quiet moment, then runs
`cos restart <its initiative> manager` (or the hub's `restart`) as the last thing in its turn.
The manager asks the owner in one line first, journals, then runs `cos restart --manager` (or the
hub's `restart`) last in its turn. Restart the hubs before resuming message handoffs in log mode.
