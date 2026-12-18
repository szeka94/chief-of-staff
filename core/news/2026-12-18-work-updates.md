---
id: work-updates
for: both
restart: true
title: Track worker milestones
---
Use `open_agent` with `preview: true` to check a fresh worker's harness, model and permissions.
A new ordinary worker can take a model id. The existing launcher and approval rules still apply.

For delegated work, load the open-agent skill. Ask the worker to call `progress` when it starts,
keep the returned id and reuse it for milestones and its final report. Read the job by id.
Check the artifact before recording `acknowledged`. The owner sees recent work in Chat with Alt T.
A queued, claimed or typed message still needs confirmation before you repeat an action.

See section 20 of `docs/GUIDE.md`.

Journal `HH:MM [global] news: work updates, <what you did>` before restarting.
An initiative manager restarts itself at a quiet moment with no outstanding work waiting on it.
Run `cos restart <initiative> manager` last and end the turn. The portfolio manager first asks
the owner for a brief interruption. With approval, run `cos restart --manager` last and end the turn.
