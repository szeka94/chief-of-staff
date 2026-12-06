---
id: attention-list
for: both
restart: true
title: You can see the Attention list (the hub's attention), and items pass a decision dispatcher
---
The hub has a new tool, `attention`: it lists the owner's Attention items you may see. The hub
decides what that is from who you are: the manager sees every item in every initiative, an
initiative manager its own initiative's only, any other agent the items it raised. `state` is
`open` (the default), `answered` (answered or dropped: the history, each with the owner's choice,
answers, note and who decided) or `all`; `initiative` narrows it; `id` shows one item in full.

Nothing about raising changes. `raise`, `answer` and decisions from outboxes work as before. Every
item now passes a decision dispatcher before it reaches the owner, chosen in `manager.toml`
(`[attention] dispatcher`); the only one shipped, `passthrough` (the default), leaves every item to
the owner, as before. If an item is ever decided for the owner, its answer reaches the raiser like
the owner's, naming who decided. The design: `docs/design/attention-dispatch.md`.

**When to use it:** before you `raise`, to see whether it is there already; before you recommend,
to read how the owner answered similar items (`state: answered`). The manager: for the briefing's
open items, and to find an item's id when the owner answers in chat.

**How to start:**
1. Restart (below), so this session has `attention`.
2. Call it once (`attention` with no arguments) to see what is open for you.
3. An initiative manager: read the `initiative-manager` skill's "Reporting up" again. The manager:
   add an `attention_dispatcher` section to `sources/PLAYBOOK.md` from
   `core/templates/PLAYBOOK.md` (a line of that kind says the dispatcher fell back).

**Journal:** `HH:MM [global] news: attention tool loaded; <n> items open`.

Restarting:

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight). It journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart` once it has it) as the last thing in its turn, and ends the turn.
- The manager restarts only after the owner says yes. It asks in one line, journals, then runs
  `cos restart --manager` (or the hub's `restart`) last in its turn.
