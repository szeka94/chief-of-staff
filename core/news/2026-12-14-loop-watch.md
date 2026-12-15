---
id: loop-watch
for: initiative-manager
title: Watch configured loops for stalls and stops
---
The initiative manager can watch its own recurring processes. A loop that's waiting too long or
is off unexpectedly raises an important signal. A recovery is info. Intended stops stay quiet.
The source checks state only; it does not start or stop anything.

**When to use it:** only for loops the owner has agreed to watch. The portfolio manager does
not watch loops while their initiative manager is down.

**How to start:** add `[loops.<process>]` entries to your `initiative.toml`, using
`core/templates/initiative.toml` as an example. From the manager's home run `cos check <i>`.
Copy the loop section of `core/templates/PLAYBOOK.md` into your `sources/PLAYBOOK.md`, keeping your
own rules. The next classic watch loads it. If the hub is already watching signals, it loads the
source when your session next starts. `python3 core/bin/signals.py --list` lists the source once
configured; `--try initiative_loops` runs a poll without saving it.

For process-compose, set its Unix `socket` and name the optional `<loop>-secrets` `gate` if one
exists. A loop that can't do its work should exit nonzero. For an intended stop, have it print
`[stop]` as its last log line on SIGINT or SIGTERM. Core does not ship a gate script.

**Journal:** `HH:MM [shop] news: loop-watch: <what is watched, or left off>`.
