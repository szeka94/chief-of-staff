---
id: session-follow
for: both
restart: true
title: /clear and /resume no longer leave the hub on the old conversation
---
After a `/clear` or `/resume` in your terminal, your hub follows the new conversation: its
`cos.session` label, the chat window, the session your Attention items carry, and `restart`,
which now resumes the conversation you are on, not the one your session started with. A
SessionStart hook in your settings (`core/bin/cos-session.py hook`) records it; `cos migrate`
adds the hook to an older home. In the chat, a slash command shows as one quiet line
("Conversation cleared", "Ran /model") instead of a message waiting for you forever.

**How to start:** `cos migrate`, then restart once (`restart`) so your hub runs the new code. If
your home has its own SessionStart hook that relabels `cos.session` on `clear|resume`, remove it
and its script: core does this now.

**Journal:** `HH:MM [global] news: <what you did>`.
