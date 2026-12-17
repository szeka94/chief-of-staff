---
id: permission-answers
for: both
restart: true
title: Permission answers work again after a policy change, and a rule closes the requests it covers
---
Sessions started before the last policy fields (`protected_paths`, `hidden_paths`) fail on
`decide_permission` with `grant`: "unknown policy field". After one restart this can't come back: a grant
runs in a fresh process. A request now follows a reviewer that restarts, instead of going straight up. A
rule added with `policy.py grant` closes the waiting requests it covers, also in the owner's Attention.

**When to use it:** Restart once. Until then, the manager answers from its shell:
`python3 core/bin/policy.py decide <request> --verdict grant --scope task`. An initiative manager
that can't restart yet answers with `escalate`.

**How to start:** An initiative manager restarts itself at a quiet moment, with no worker waiting and
nothing mid-flight. Journal first, then call the hub's `restart` (or run `cos restart <your initiative>
manager`) as the last thing in your turn and end the turn. The manager restarts only with the owner's yes:
ask in one line, then journal and call the hub's `restart` (or run `cos restart --manager`) last in your turn.

**Journal:** `HH:MM [global] news: restarted for the permission answers`.
