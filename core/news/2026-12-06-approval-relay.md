---
id: approval-relay
for: both
restart: true
title: The owner's click in Attention now answers Claude Code's permission prompts
---
Your hub now relays some of Claude Code's own permission prompts into the owner's Attention list:
those `manager.toml`'s `[attention] relay` names, by default only `gh pr merge` (any other prompt
stays in your terminal, as before). When your session stops at such a prompt (an `ask` rule like
`Bash(gh pr merge *)` holds the call), the hub raises it as an item, kind `approve`, key `permission-<id>`, with the exact call and the buttons
Allow and Deny. The owner's click goes straight to your Claude Code as the prompt's answer: the
command runs, or is refused, and you see that as the tool's result. No answer message comes to a
manager for it, and nobody but the owner answers it (`answer` refuses one). This fixes merges the
owner approved in Attention being refused by the auto-mode check when the answer arrived while you
were busy.

**When to use it:** merges, once the owner has given you the `ask` rule (their settings line; never
add it yourself). Raise "Merge PR #N?" naming the PR, then run one plain `gh pr merge N --merge
--match-head-commit <sha>` while the item is still open: the prompt's item replaces it, one click.
Your session waits at the prompt until they answer; do it when nothing else is pending. Also a new
rule for everyone: what waits on the owner is an Attention item, always, never a "reply X" in chat
alone; an answered item that the harness refused is raised again at once with the key plus
`-blocked`, saying the exact error and what unblocks it (the `attention-answer` skill's Limits; the
initiative-manager skill's decisions paragraph).

**How to start:** read the new Limits of the `attention-answer` skill
(`.claude/skills/attention-answer/SKILL.md`; an initiative manager: under `$MANAGER_HOME`) and, an
initiative manager, the two paragraphs after "A decision with options" in the initiative-manager
skill. The hub changed, so it relays prompts only after a restart:

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight): it journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart`) as the last thing in its turn, and ends the turn. Its tab closes and
  opens again on the same conversation, a few seconds later.
- The manager restarts only after the owner says yes (its tab closes for a few seconds): it asks
  in one line, journals, then runs `cos restart --manager` (or the hub's `restart`) last in its
  turn.

**Journal:** `HH:MM [global] news: approval-relay: read the rule; restarted`.
