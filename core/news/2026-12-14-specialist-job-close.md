---
id: specialist-job-close
for: both
restart: true
title: Close and resume specialist jobs
---
Closing a specialist job keeps a copy of its transcript and launch manifest. The archive is for
the manager only. Resuming the job reopens the original conversation without sending the brief again.

**When to use it:** Close a specialist once its work has landed. Resume the job only if that
conversation needs to continue.

**How to start:** Call `close_agent` with the specialist's live agent id. To resume, call
`open_agent` with `specialist`, `resume` (the job id returned by `close_agent`), and the same
`initiative`. The manager omits `initiative` for an owner job. Omit `job`, `task`, `folder` and
`harness` on resume.

**Journal:** `HH:MM [global] news: read how to close and resume specialist jobs`.

An initiative manager restarts at a quiet moment, with no work mid-flight and no worker waiting.
Journal first, then run `cos restart <initiative> manager` as the last action and end the turn.
The manager asks the owner first; after a yes, journal and run `cos restart --manager` last.
