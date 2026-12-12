---
id: clean-agent-read
for: both
title: Read an agent's conversation without its terminal chrome
---
`read_agent` now shows the live agent's harness, state and recent conversation. When the hub cannot
identify the record, it shows a cleaned screen instead.

**When to use it:** Look at an agent's progress or see why it is blocked without asking it to pause.

**How to start:** Call `read_agent` with its id from `list_agents`. Use `mode: transcript` to go
further back, or `mode: raw` for the original screen. This takes effect when your hub next starts.

**Journal:** `HH:MM [global] news: read_agent now defaults to a clean conversation`.
