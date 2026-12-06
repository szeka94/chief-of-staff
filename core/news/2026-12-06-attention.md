---
id: attention
for: both
restart: true
title: Attention is new
---
Attention is the owner's list, in Herdr, of the things that need them: a review, an approval, a
merge, an error, a question. An agent puts an item in it with the hub's new `raise` tool; the owner
reads it beside the list, answers with buttons (or drops it, or opens the agent's conversation
beside it to talk it over), and the answer comes back to the agent that raised it through the hub,
as a message from `owner` (kind `answer` or `dropped`). Items are files in the manager's home
(`attention/`); the design is `docs/design/attention.md`, the how-to `docs/GUIDE.md` section 15.

**When to use it:** a `decision` an initiative manager sends the manager becomes an item by itself
(the `attention_decisions` source): keep sending one for a question answerable in one line. `raise`
when the owner has to choose between options, answer several questions, or read a file first:
give a stable `key` (the same key updates the item), `title`, `kind`, `about`, `decide`, your
`recommendation`, the `options`, any `questions`, and the `file`. When the owner answers you in chat
instead, record it with the hub's `answer` (the item's id), so it leaves their list.

**How to start:**
1. Restart (below), so this session has `raise` and `answer`.
2. The manager: list what is open with `python3 core/bin/attention.py list`, and from now on put
   the open items in every briefing (the `records` skill, Briefings). An initiative manager: read
   the `initiative-manager` skill's "Reporting up" again.
3. The owner opens the list with the command palette's "Attention". The manager also tells them,
   once, about the summary block for the top of the right column (a layout change they make).

**Journal:** `HH:MM [global] news: Attention: restarted, raise and answer loaded; <n> items open`.

Restarting:

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight). It journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart` once it has it) as the last thing in its turn, and ends the turn.
- The manager restarts only after the owner says yes. It asks in one line, journals, then runs
  `cos restart --manager` last in its turn.
