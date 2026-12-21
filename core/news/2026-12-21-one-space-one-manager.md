---
id: one-space-one-manager
for: both
restart: false
title: One space and one initiative manager per initiative, kept by cos and the hub
---
A stack CLI that a command part runs can build its own space beside the initiative's, under the
same name, and start a second initiative manager in its first tab. cos now merges that space into
the initiative's own right after the start (its running tabs move, nothing is ended, the empty space
closes), and `cos hub-check` does the same within a minute for any it finds. The hub refuses a
second initiative manager of the same initiative when it registers: it closes that session's pane.

**When to use it:** you don't call anything. If `cos run`, `cos hub-check` or a start says
"moved tab … into space …" or "closed space …, a second one under its name", that was it. An item
"a second initiative manager could not be closed" names the terminal to close by hand.

**How to start:** `cos hub-check --dry-run` lists an initiative more than one space answers to.
If your stack CLI can start without its agent (`--no-agent`), ask for it in its `run` line: the
refused second session then never starts.

**Journal:** `HH:MM [global] news: one space and one initiative manager per initiative`.
