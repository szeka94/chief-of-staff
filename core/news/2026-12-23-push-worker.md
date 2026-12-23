---
id: push-worker
for: both
title: push_worker now reaches initiative managers, and more deploy files are held
---
The note on unattended Codex workers said a held push is yours with `push_worker`. The hub did not
offer that tool to any initiative manager, so there was no way to use it. It does from your next restart.

A Codex worker's push is now held when it changes a deploy, infrastructure, release or migration file by
name, at any depth. Other files that run, build or configure something go through, and you get a message
that names them when the pull request opens: look at those before you merge. Workers also have `changes`,
which lists what a commit would take.

**When to use it:** when a worker says its push was refused for CI or deploy files. Call `push_worker` with
its id, read the changes it shows, then call it again with the commit it names in `approve`.

**How to start:** restart at a quiet moment.

**Journal:** `HH:MM [global] news: push_worker, from my next restart`.
