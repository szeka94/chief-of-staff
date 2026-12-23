---
id: codex-worktree-only
for: both
title: A Codex worker opens only in a git worktree of its own
---
`open_agent` with harness `codex` now needs `folder`, a git worktree made for that worker:
`git worktree add <folder> -b feat/<name> <base>`. The initiative's own folder is refused, also on resume. A
worker writes its folder with nobody watching, and that one holds what runs outside its sandbox, like the
Claude launcher.

**When to use it:** each time you open a Codex worker. If one ran in the initiative's own folder before today,
look at what it left there (`git status`, and files git ignores) before you start anything from it.

**How to start:** restart at a quiet moment.

**Journal:** `HH:MM [global] news: Codex workers only in a worktree`.
