---
id: restart-robust
for: manager
title: cos restart starts a launcher that won't resume afresh, and tells you when a restart fails (restart_failed)
---
`cos restart` used to count a tab as back once its terminal was live. A launcher that refuses
`--resume` prints why and exits, and the tab's shell stays live, so the restart left a dead tab and
nobody heard. Now cos waits until the tab runs Claude Code. When the resumed one doesn't, it starts
the part afresh with its first message and says so: the session comes back without its
conversation. If the fresh start fails too, you get an `IMPORTANT [<i>] restart_failed` line with the
reason, the tab's last lines and the command that starts it again. A session whose hub started
before it registered its session id can now be restarted from outside too (cos reads the id from its
hub's process).

**When to use it:** an initiative whose launcher always starts a new session gets `resume = false`
on its `[parts.manager]` in `initiatives/<i>/initiative.toml` (then `cos check <i>`). cos then
skips the attempt and starts it afresh at once, and a session that restarts itself is told
beforehand that it will lose its conversation. Without the key it still works, a minute slower. A
`restart_failed` line: follow its action once (`cos run <i> manager`).

**How to start:**
1. Copy the `restart_failed` section of `core/templates/PLAYBOOK.md` into `sources/PLAYBOOK.md`
   (before `## news`), with your owner's name for `{{owner}}`, and commit it.
2. For each initiative whose restart came back as a fresh session or a dead tab, add
   `resume = false` to its manager part and run `cos check <i>`.

**Journal:** `HH:MM [global] news: restart-robust: playbook section added; resume = false on <initiatives, or none>`.
