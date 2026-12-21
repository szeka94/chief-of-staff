---
id: doctor-subscription
for: manager
title: Doctor runs on the owner's subscription, paced, and its silence is raised
---
Doctor's background investigations now run on the owner's own Claude Code login (their
subscription), never an API key: the runner drops every `ANTHROPIC_*` variable and starts Claude
Code in `--safe-mode` instead of `--bare`. Because the runs share the owner's subscription, they
are paced: one at a time, at most 4 an hour and 24 a day by default (`[specialists]
background_per_hour` and `background_per_day` in `manager.toml`), and every run waits after a
usage limit without using up a report's attempts. A backlog is worked off over hours.

`cos status` now prints a `doctor:` line, and `cos hub-check` raises one Attention item (key
`doctor-silent`), while feedback waits and Doctor isn't working it off: `background_claude` not
set, no doctor ready for the owner, or no investigation in 6 hours. It closes by itself once Doctor
runs again.

**When to use it:** when the item appears, or the owner asks whether Doctor is running. Don't ask
the owner for an API key for Doctor: it needs none.

**How to start:** `cos status` (the `doctor:` line, if any), then the fix it names. GUIDE section 19
has the details; DEBUGGING.md, "Feedback waits and Doctor is silent", the order to look in.

**Journal:** `HH:MM [global] news: Doctor runs on the owner's subscription; cos hub-check raises its silence`.
