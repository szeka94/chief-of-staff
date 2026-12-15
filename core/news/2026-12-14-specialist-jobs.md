---
id: specialist-jobs
for: both
restart: true
title: Open jobs for onboarded specialists
---
A job starts a specialist in its home's space after its interface and inputs pass. The hub's
`status` shows the initiative's recorded interfaces. A changed class needs the owner's yes again.

**When to use it:** A specialist in your home is already onboarded for the work.

**How to start:** Load `open-agent`. Prepare the job brief and inputs, then call `open_agent`
with `specialist`, `job`, and your `initiative`. The manager omits `initiative` for an owner job.

**Journal:** `HH:MM [global] news: read how to open specialist jobs`.

An initiative manager restarts at a quiet moment, with no work mid-flight and no worker waiting.
Journal first, then run `cos restart <initiative> manager` as the last action and end the turn.
The manager asks the owner first; after a yes, journal and run `cos restart --manager` last.
