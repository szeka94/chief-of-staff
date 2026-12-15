---
id: exact-action-grants
for: both
title: Exact-action approvals are available for owner verification
---
Attention can show an exact Bash command for the owner to approve once in Claude Code.
This is off by default. It does not change pi's permission review.

**When to use it:** Not yet. The owner needs to see one grant fire in a live session first.

**How to start:** Keep working as before. For the owner's test, the opt-in is
`[attention] action_grants = true` in `manager.toml`. The command
`python3 core/lib/hub.py action-grants-settings "$MANAGER_HOME"` prints the Bash
`PermissionRequest` hook to add alongside existing Claude Code hooks. It does not edit settings or change pi launches.
A hook that does not grant leaves the usual permission prompt and relay alone.

**Journal:** `HH:MM [global] news: exact-action approvals await owner verification`.
