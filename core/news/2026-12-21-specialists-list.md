---
id: specialists-list
for: both
title: The window lists the specialists, with Run into the space shown
---
The Herdr window's sidebar has a **Specialists** section under the Initiatives (once the owner has
run `install-mod` and `install-layout`): every class in the store, what it does, and what it takes
in the initiative of the space shown. Run on a ready class opens a job there, as
`open_agent(initiative, specialist=<class>)` does, and the specialist asks the owner what the job
is. `specialist.py list [--json] [--target <i|owner>]` says the same in a shell.

**What changes for you:** the owner may start a specialist in your initiative from the window. Its
tab appears in your space and is yours to follow like any job you opened; close it with
`close_agent` when its work has landed. A row that says Needs setup or Check failed in your
initiative is yours to fix (`.claude/skills/initiative-manager/SPECIALISTS.md`).

**How to start:** nothing to do. The owner is asked once to add the section.

**Journal:** `HH:MM [global] news: read about the Specialists list`.
