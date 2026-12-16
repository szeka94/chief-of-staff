---
id: debug-trace
for: both
restart: false
title: A debug trace of every agent's tool calls and of Herdr, and `cos logs` to read it
---
With `[debug] trace = true` in the manager's `manager.toml`, hooks in your settings write one
short line per session start, prompt, tool call and result, and a follower writes Herdr's terminal
events and window errors, under `~/.local/state/cos/trace/`. Values are cut short and anything
like a credential is redacted; contents, prompts and message bodies are never kept.

**When to use it:** whenever something went wrong and you need to know what happened, in your own
session, another agent's, the hub's or the window's: the `debug-cos` skill has the order, and
`docs/DEBUGGING.md` every log. Before changing a Herdr mod, load the `herdr-mod` skill.

**How to start:** `cos logs --since 1h` (add `--agent`, `--tool`, `--errors`, `--herdr`).
`cos migrate` wires the hooks into the manager's and initiative managers' settings; new sessions
get them.

**Journal:** `HH:MM [global] news: debug trace and cos logs`.
