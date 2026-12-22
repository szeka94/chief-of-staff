---
name: session-start
description: How the manager starts a session, and how it picks up again after a compaction - read the records, write the daily note if it's due, check queued messages, brief the owner. Use at the first prompt of every new manager session ("Load the session-start skill…", sent by `cos start --manager`, from the launcher or the window's Start manager chip; in a plain terminal, at the owner's first message), whenever the SessionStart hook says the context was compacted, and when you're unsure what was going on.
---

# Starting a session

Before normal startup or compaction, follow any migration instructions supplied by the hub.
Without the hub, run `python3 core/bin/cos.py layout --home "$PWD"` in the manager home.
For `legacy`, load `migrate-install` and stop here. Continue only for a split home.

A restart or a compaction must lose nothing: everything you need is in the records. Read them
before you say anything about the state of things.

`cos start --manager` and the window's Start manager chip start a fresh conversation. The records
are the handoff from the previous session. To use managed fleet reload after a sync, journal first.
If the owner has delegated portfolio reload, request `restart()` at the end of your turn. Check
`restart(status=true)` after the handoff for registration and verified tools. If delegation or
launcher evidence is missing, leave the session open and report the blocker.

The hub delivers queued signals. Use `read_messages` at startup and after compaction.
For the bus engine, follow `BUS.md` beside this file.

## A new session

Load the shared feedback skill with cos `feedback_guide` when the tool is available.

1. **Read the records:** the hub's `context` tool first, every part of it (your playbook, local
   procedures and `state.md`, and your mission and this skill when your session doesn't have them:
   the hub's instructions only carry a short card). Don't read those files again by hand: what you
   load now, every later message carries. Then today's `journal.md`, and the last few entries of the
   newest file in `archive/journal/` (`ls archive/journal/ | tail -1`, then `tail -c 4000`). Then
   `TODO.md`.
2. **See what's running:** `hc ls --json` (the agents and their state) and `herdr-app ls` (the
   spaces). Only look: **never start, restart or stop an initiative's stack or agents at session
   start.** What isn't running stays off until the owner starts it, or a signal says it should run.
3. Take waiting messages with `read_messages`. New mailbox entries come whole. An earlier one is a
   line with its file: read it when the journal doesn't say what became of it. The hub owns signal
   delivery.
4. **The daily note:** after 06:00, if `briefings/<today>.md` doesn't exist, write it (the
   `records` skill). Don't interrupt the owner with it.
5. **Brief the owner**, unless they opened with something else (then answer that first, and offer
   the briefing in one line). Journal queued signals before briefing. The briefing shape is in the `records`
   skill (Briefings and proposals) and `core/templates/daily-note.md`.

## After a compaction

Refresh your effective instructions with the hub's `context` tool (`cos context` without the hub)
and pick up without re-briefing.

1. Re-read today's `journal.md` and `TODO.md`: what you raised, decided and promised today.
2. Re-read the charter (`initiatives/<i>/charter.md`) and `state.md` of the initiative in focus,
   if one was.
3. Check `read_messages` and the agents you were following.
4. Carry on with what you were doing. Brief only if the owner asks.
