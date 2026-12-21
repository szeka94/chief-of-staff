---
id: im-lifecycle
for: manager
restart: true
title: One restart brings an initiative manager back from any state
---
The hub's `restart` (and `cos restart <i>`) now brings an initiative manager back on its last
conversation whatever state it is in: running, gone (no tab), or a tab that holds only the shell
its agent left (it ended, or never got past a prompt). With no registered session it reads Claude
Code's transcripts of the initiative's folder and resumes the newest conversation that began with
the manager's first message; when there is none, or the launcher won't resume, it starts afresh and
says so. `status` and `send` no longer count a tab that holds a shell as a running manager, and a
second start of a manager that runs or is starting waits for it instead of opening another.

cos now records Claude Code's trust in each initiative manager's home before it starts it (the
home is passed with `--add-dir`, and an untrusted home stopped the start at a question nobody saw).
`cos trust` does it for every home at once; `cos migrate` runs it.

Two new things in `initiative.toml`: `off = true` on `[parts.manager]` keeps that manager off
(`cos run`, `cos restart` and fleet starts leave it); and when two spaces answer to an initiative's
space name, `cos run` and `cos restart` refuse and name the one to close.

**When to use it:** an initiative manager that is down, stuck at a prompt, or a plain shell: call
`restart` with its name, once. Don't stop and start it by hand: that loses its conversation.

**How to start:**
1. `cos migrate` (or `cos trust`) once, so every home is trusted.
2. For an initiative its owner wants without a running manager, add `off = true` to its
   `[parts.manager]` and run `cos check <i>`.

**Journal:** `HH:MM [global] news: im-lifecycle: homes trusted; off = true on <initiatives, or none>`.
