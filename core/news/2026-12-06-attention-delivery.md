---
id: attention-delivery
for: both
restart: true
title: Every Attention answer now comes to you, to relay (attention-answer)
---
The owner's answers in Attention no longer go straight to the agent that raised the item. Every
answer (Submit, Drop, one recorded from chat, the decision dispatcher's) comes to the item's
initiative manager, or to the manager for an item of no initiative (or of an initiative without
an initiative manager), as a hub message from `owner`, kind `answer` or `dropped`, which wakes you.
It names the agent that raised the item, whether it runs now, its session, and the item. When you
aren't running, the answer waits in `attention/pending/` and your hub delivers it when your session
starts, oldest first; nothing goes into your `inbox/` any more. A new core skill,
`attention-answer`, says what to do with one.

**When to use it:** every time such a message arrives. Load `attention-answer` and follow it: act
on it when you raised the item; relay it with `send` to the agent that raised it while it runs;
when it has ended, resume it (`python3 core/bin/attention.py resume <item id>`; an initiative
manager: `python3 "$MANAGER_HOME/core/bin/attention.py" resume <item id>`) or brief a worker; journal
it in one line. Never change the answer. An answer you record yourself with `answer` isn't sent
back to you: relay it the same way.

**How to start:**
- **An initiative manager:** link the skill into your home, then commit the link:
  `ln -s ../../../../.claude/skills/attention-answer "$MANAGER_HOME/.claude/skills/attention-answer"`
  then `git -C "$MANAGER_HOME" add -- .claude/skills/attention-answer` and
  `git -C "$MANAGER_HOME" commit -m "<initiative>: attention-answer skill" -- .claude/skills/attention-answer`.
  Until you restart, read it at `<parent>/.claude/skills/attention-answer/SKILL.md` (your
  `manager.toml`'s `[instance] parent`). Then restart, as below.
- **The manager:** the skill is in `.claude/skills/` already. Copy the `attention_pending` section
  of `core/templates/PLAYBOOK.md` into `sources/PLAYBOOK.md` (before `## news`), with your owner's
  name for `{{owner}}`, and commit it: the new default source `attention_pending` tells you when an
  answer has waited 15 minutes for an initiative manager that doesn't start. Then ask the owner
  whether to restart, as below.

The hub changed (it delivers waiting answers when a session starts, and `answer` routes the new
way), so you have it only after a restart:

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight): it journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart`) as the last thing in its turn, and ends the turn. Its tab closes and
  opens again on the same conversation, a few seconds later.
- The manager restarts only after the owner says yes (its tab closes for a few seconds): it asks
  in one line, journals, then runs `cos restart --manager` (or the hub's `restart`) last in its
  turn.

**Journal:** `HH:MM [global] news: attention-delivery: <skill linked / playbook section added>; restarted`.
