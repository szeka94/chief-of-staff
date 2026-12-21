---
id: board-access
for: both
restart: true
title: Initiative managers write to their own board with no prompt
---
An initiative's `initiative.toml` can now name its ticket board in a `[board]` table: the board
connector's tools and the board's project id. With it, the initiative manager creates and updates
work items, comments, states, cycles, modules and labels on that board with no permission prompt
and no auto-mode review. A hook in its settings (`core/bin/board-gate.py`) decides. Deletes, and
writes on any other board, still stop at a prompt for the owner. `cos migrate` adds the hook to
every initiative manager's settings. Its workers get it only from the user-level hook (below).

A relayed owner answer is written as relayed: "<owner> (via the manager)", never as the owner's
own words (the initiative-manager skill, "Write a relayed answer as relayed").

**When to use it:** for each initiative that keeps tickets on a board.

**How to start (the manager):**
1. `cos migrate` (it wires the hook into every initiative manager's `.claude/settings.json`).
2. For each initiative with a board, add to `initiatives/<i>/initiative.toml` the table below. The
   project id comes from the board conventions in its repo's ticket notes. Then run `cos check <i>`.
   ```toml
   [board]
   tools   = ["mcp__claude_ai_Plane_MCP__*"]
   project = "<its board's project id>"
   ```
   Use the tool prefix that board's connector has in its sessions.
3. The `board-workers` ask: the owner decides whether workers get the same rule
   (`python3 core/bin/board-gate.py wire --user`).
4. Each initiative manager gets this note too and restarts itself to load its new settings. If you
   restart one yourself, use `cos restart <i> manager` from your shell: a hub started before this
   release reads `[board]` as an unknown key, and its `restart` refuses that initiative.

**How to start (an initiative manager):** write relayed owner answers as relayed from now on. When
a board write you expected to go through stops at a prompt, tell the manager. Restart yourself at a
quiet moment (no worker waiting on you, nothing mid-flight): journal first, then run
`cos restart <your initiative> manager` from your shell as the last thing in your turn, and end the
turn. Your tab closes and opens again on the same conversation, with the new settings. The manager
restarts only after the owner says yes.

**Journal:** `HH:MM [global] news: board-access: [board] for <initiatives>; workers <yes/no/asked>`.
