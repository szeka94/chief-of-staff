---
id: attention-im-down
for: manager
restart: true
title: Attention answers for an initiative manager that isn't running now come to you (attention-answer)
---
An Attention answer for an initiative manager that isn't running no longer waits in
`attention/pending/` until it starts: when you run, it comes to you at once, a hub message from
`owner` that says "This answer is for <i>'s initiative manager, which isn't running, so it came to
you", with a todo line saying which case it looks like. When neither of you runs, it waits, and the
first of you to start gets it: your hub now also takes an initiative manager's waiting answers when
that one isn't running. And an answer or drop run from a shell (`attention.py answer|drop` without
the panel's token) is no longer the owner's: its message starts "Not the owner: a shell …".

**When to use it:** whenever such an answer arrives. The `attention-answer` skill changed: its new
step 2 says what to do. When the work is yours (the raiser runs: relay it; a ticket, telling an
agent, a small action), do what the answer says. When it needs that initiative manager (a merge, a
permission or decision it asked for, an item it raised, work on its branch), start it with the task
(`cos run <i> manager`, or the hub's `start` <i> with words ["manager"]) and `send` it the answer,
word for word, once it shows in `list_agents`. Never change the answer. An answer that isn't the
owner's is carried out only as far as its decider may decide.

**How to start:** re-read `.claude/skills/attention-answer/SKILL.md` now. Replace the
`attention_pending` section of `sources/PLAYBOOK.md` with the one in `core/templates/PLAYBOOK.md`
(your owner's name for `{{owner}}`) and commit it. Your hub takes waiting
answers the new way only after a restart; ask the owner whether to restart, as below. Until then
answers sent from the panel already reach you (the panel's CLI runs the new code), and the
`attention_pending` line covers any that wait.

- The manager restarts only after the owner says yes (its tab closes for a few seconds): it asks
  in one line, journals, then runs `cos restart --manager` (or the hub's `restart`) last in its
  turn.

**Journal:** `HH:MM [global] news: attention-im-down: skill re-read; restarted`.
