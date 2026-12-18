---
name: session-start
description: How the manager starts a session, and how it picks up again after a compaction - read the records, arm the signal watch, write the daily note if it's due, flush what's waiting, brief the owner. Use at the first prompt of every new manager session ("Load the session-start skill…", sent by `cos start --manager`, from the launcher or the window's Start manager chip; in a plain terminal, at the owner's first message), whenever the SessionStart hook says the context was compacted, and when you're unsure what was going on.
---

# Starting a session

A restart or a compaction must lose nothing: everything you need is in the records. Read them
before you say anything about the state of things.

A new session is always fresh: `cos start --manager` (the launcher, the window's Start manager
chip, or `cos restart --manager` when your tab was gone) never resumes an old conversation. What
the last session didn't write down is gone, so read the records before you guess.

If the hub's instructions say it is watching signals, skip the steps below that arm or check the watch.
When they say it delivers or queues signals from the bus, `BUS.md` beside this file says what
replaces them.

## A new session

Load the shared feedback skill with cos `feedback_guide` when the tool is available.

1. **Read the records:** `state.md`, today's `journal.md`, and the end of the newest file in
   `archive/journal/` (`ls archive/journal/ | tail -1`). Then `TODO.md`.
2. **See what's running:** `hc ls --json` (the agents and their state) and `herdr-app ls` (the
   spaces). Only look: **never start, restart or stop an initiative's stack or agents at session
   start.** What isn't running stays off until the owner starts it, or a signal says it should run.
3. **Arm the signal watch** in the background (the `signals` skill), unless the owner said not to
   (this session, or in today's journal). Exit 3 ("already running") means it's armed: fine.
4. **The daily note:** after 06:00, if `briefings/<today>.md` doesn't exist, write it (the
   `records` skill). Don't interrupt the owner with it.
5. **Brief the owner**, unless they opened with something else (then answer that first, and offer
   the briefing in one line). Flush the waiting signals first
   (`python3 core/bin/signals.py --flush`) and journal them. The briefing shape is in the `records`
   skill (Briefings and proposals) and `core/templates/daily-note.md`.

## After a compaction

The summary keeps the gist, not the details. Pick up without re-briefing:

1. Re-read today's `journal.md` and `TODO.md`: what you raised, decided and promised today.
2. Re-read the charter (`initiatives/<i>/charter.md`) and `state.md` of the initiative in focus,
   if one was.
3. Check the watch is still armed (the `signals` skill; exit 3 means yes) and that the agents you
   were following are still there (`hc ls --json`).
4. Carry on with what you were doing. Brief only if the owner asks.

## Your fork's own rules
If `overrides/session-start.md` exists in this repo, read it now: it holds this fork's additions to
this skill, and where the two differ, it wins.
