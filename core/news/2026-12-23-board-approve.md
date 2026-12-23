---
id: board-approve
for: both
title: The owner approves which board each initiative writes to
---
An agent can edit its own `initiative.toml`, and with a new name in `[board]` it could write to another project with
no prompt. After the owner's first `cos board approve`, a write is allowed only while `[board]` is the approved one. A
changed one asks, `cos check` names it, and so does a `board_claims` line, which also tells you when the approval file
itself changed.

A write on the initiative's own project now also asks when it names another project's work item (`BLOG-12`) or project,
and creating a project always asks.

**How to start (the manager):**
1. Run `cos board`. Each board should have its `names`, and none should be claimed twice.
2. Hand the owner `cos board approve` with the `command-for-owner` skill. It lists the boards, and Enter approves them.
3. After every wanted change of a `[board]`, do step 2 again.

**How to start (an initiative manager):** ask the manager before you change `[board]`.

**Journal:** `HH:MM [global] news: board-approve: boards approved by the owner`.
