# Release notes for agents

Each `.md` file here tells the agents something a release changed in how they work: a new hub
tool, a new skill, a new way to do something they already do. After a pull that brings a new
file, the `news` source (`core/sources/news.py`, a core default) gives each home it is for one
line, once:

    INFO news: Attention is new → read /…/core/news/2026-12-06-attention.md and follow it

The manager and the initiative managers run all day. A changed skill reaches them only at their
next start or compaction, and a new hub tool only after a restart, so without this they keep
working the old way. The owner hears about a release through `core/recommendations/`; this folder
is the agents' side.

## When to add one

Add one when a pull request changes how the manager or an initiative manager should work, in the
same pull request. A fix that changes nothing they do needs none, and neither does a change the
owner must switch on (that is a recommendation, `core/recommendations/README.md`; a change can
have both).

## The file

Name it `YYYY-MM-DD-<id>.md`, dated on the day the PR is made, so that notes arrive in the order
they shipped.

```markdown
---
id: attention
for: both
restart: true
title: Attention is new
---
What's new, in two or three sentences, for an agent that has never seen it.

**When to use it:** …

**How to start:** the exact steps (a command, a tool call, the skill to load).

**Journal:** `HH:MM [global] news: <what you did>`.
```

- **`id`**: lowercase-with-dashes, the part of the file name after the date. It never changes once
  released: a home remembers the notes it has had by id. To say something new, add a new file.
- **`for`**: `manager`, `initiative-manager` or `both`. A home of another kind never gets it.
- **`restart`**: `true` when the change brings a hub tool (the `cos` MCP server's tools are fixed
  when a session starts), so the agent has it only after `cos restart`. The line says so, and the
  body says how (below). Also `true` when the change adds a field to a file that a running hub reads
  itself: its older code refuses the file. And `true` for a fix the readers' hubs need today: without
  the flag, an initiative manager is asked to restart for an update at most once a day. (Pi's policy files are read by a fresh process each time.)
  Leave it out otherwise.
- **`title`**: one short line; it is the signal's text.
- **The body** is read by an agent that has never seen the change: what's new, when to use it,
  exactly how to start, and what to journal. Paths are relative to the home (`core/…`); an
  initiative manager's are under `$MANAGER_HOME`.

A note with `restart: true` ends with the restart rules, as they apply to its readers:

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight): it journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart` once it has it) as the last thing in its turn, and ends the turn. Its tab
  closes and opens again on the same conversation, a few seconds later.
- The manager restarts only after the owner says yes (its tab closes for a few seconds): it asks
  in one line, journals, then runs `cos restart --manager` (or the hub's `restart`) last in its
  turn.

## How it reaches a home

- Each note becomes one info line (it rides along with the next wake, or waits an hour), in
  file-name order, once per home: the source remembers the ids it has passed on.
- A fresh install doesn't get the notes from before it existed: on its first poll the source
  counts every note dated on or before the day the home was made (its `mission.md` first
  committed; today when it isn't yet) as had. A home made earlier that pulls several releases at
  once gets each note it hasn't had, one line each.
- A broken note (no front matter, a bad field, an id that doesn't match its name) makes the
  source fail loudly (`source_down`), so it is fixed rather than silently skipped.
