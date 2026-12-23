---
id: worker-temp-and-reports
for: both
title: Codex workers: zsh heredocs work, and each has a reports folder of its own
---
**Heredocs.** In a Codex worker, `cat > file <<X` under zsh emptied the file and wrote nothing: zsh keeps the text
in `/tmp`, which is closed there. It now goes to the worker's own temporary folder. bash and sh were never affected.

**Reports.** A Codex worker now writes to `reports/codex-<its folder's name>/` only, and reads the rest of `reports/`.
While its command runs, Codex's sandbox keeps an empty `.git` in each folder it may write to. In `reports/` itself
that made `journal` refuse the managers' own files.

**`journal`** waits three seconds for such an empty `.git`, then says to try again. For a real repository it says
that the owner decides. Never delete a `.git` for it: the empty one of a killed worker goes by itself.

**A WARNING in `read_agent` or `close_agent`** about a repository in those reports: run no git over that folder or one
above it, `git status` and `git add reports` included. It could run what the worker left there.

**When to use it:** in a brief for a Codex worker, name the report's file only, or that folder. A path directly in
`reports/` is refused.

**How to start:** nothing to set. Workers opened or resumed from now on have it; tell a resumed one its new folder.

**Journal:** `HH:MM [global] news: Codex workers write reports to their own subfolder`.
