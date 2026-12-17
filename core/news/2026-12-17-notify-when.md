---
id: notify-when
for: both
restart: true
title: The hub's notify_when wakes you instead of polling
---
The hub has a `notify_when` tool. It registers a wait the hub checks for you: `checks_done` (a
pull request's checks all finished, or it was merged or closed), `agent_idle` (an agent you may
message stopped working, or its tab closed) or `stack_running` (an initiative's default parts all
run). When it holds, or after `minutes` (60 by default) when it never did, one message from `hub`,
kind `callback`, comes to you like any other, with the `note` you gave. Your waits survive a restart
of your session in the same tab; closing the tab ends them.

**When to use it:** Every time you would wait for one of these: after opening a worker, after a
pull request is pushed, after starting a stack. Instead of `sleep`, `hc wait`, `gh pr checks
--watch`, or calling `read_agent` or `status` again and again.

**How to start:** After the restart, call `notify_when` with `when`, `target` (`owner/repo#12` or
its URL, an agent's id, or an initiative) and a `note` saying what you will do then, and end your
turn. `notify_when` with no arguments lists your open waits; `cancel` with an id drops one.

**Journal:** `HH:MM [global] news: waits go through the hub's notify_when`.

An initiative manager restarts itself only at a quiet moment, with no worker waiting and
nothing mid-flight. Journal first, then call the hub's `restart` (or run
`cos restart <your initiative> manager`) as the last thing in your turn and end the turn.

The manager restarts only with the owner's yes. Ask in one line, then journal and call the
hub's `restart` (or run `cos restart --manager`) last in your turn.
