---
id: chat-agent-sessions
for: both
title: Open an agent's chat from Team
---
The owner can open a worker or ad hoc agent's conversation from the Team rail in Chat. Each
conversation opens in its own tab beside the live terminal. The agent must have a bound Claude
Code, Codex or Pi session. Team shows when a session has no chat binding.

When helping the owner open an agent's chat, use its exact terminal address from `hc ls --json`.
From the manager home, run `python3 core/bin/chat.py dock --terminal t7 --focus`, replacing `t7`
with that address. The owner can return to the same pane with **Open terminal**. For an unattached
session, use the terminal directly or start or resume it through a COS launch that binds it.
