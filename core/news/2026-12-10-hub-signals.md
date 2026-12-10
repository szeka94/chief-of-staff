---
id: hub-signals
for: both
title: The hub can watch signals without re-arming
---
With `COS_HUB_SIGNALS=1`, a manager's hub can watch signals and push the waiting lines as one
message. The same lines are logged, and `signals.py --flush` still works at a briefing.

**When to use it:** if the hub's instructions say it is watching signals, handle messages from
`signals` (kind `signals`) as wakes with the `signals` skill. Do not start or re-arm the classic
watch. If the hub doesn't say it is watching, keep arming the classic watch as before.

**How to start:** wait for the owner to opt in and restart the session. If the old watch is still
running, the hub takes over when it ends. If the owner wants a periodic wake, copy
`core/sources/timer.py` to the home's `sources/timer.py`, set `MINUTES` to the agreed interval,
and add a `timer` section to `sources/PLAYBOOK.md` saying what to do on each wake. The watch
loads the source at its next start.

**Journal:** `HH:MM [global] news: hub-signals: <kept the classic watch / switched to the hub>`.
