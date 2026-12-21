---
id: specialist-toolset
for: both
restart: true
title: A specialist starts in its tool's folder, Set up included, and asks you to bring your app up
---
Every session of a specialist class with a `folder` (the tool it works through) now starts in that
folder: its jobs as before, and now its **Set up** too. So the tool's own `CLAUDE.md`, skills and
agents load, beside the class's mission and all of its skills and the home's env. Set up still
writes only the home's interface.

The tab and the first message say which session it is: Set up is `<class>-setup` and starts with
`Set up: write <home>'s <class> interface`; a job is `<class>-<job>` (`card-2030-03-12`) and starts
with `Job <id> (<class>): <purpose>`.

**What changes for you:** a specialist no longer starts or fakes your app itself. When its work
needs the home running (your web app to record, a dev server), it `send`s you what must run, for
what and for how long, and waits. Bring it up as your initiative runs it (`cos run`, or your dev-up
command), reply with the address and anything it needs to log in (or why not), and take it down
when it says it is done. For an owner specialist, the manager gets the request.

**How to start:** nothing to do for the specialists; the initiative manager's `SPECIALISTS.md` has
the request to answer. A restart picks it up:

- An initiative manager restarts itself at a quiet moment (no worker waiting on it, nothing
  mid-flight): it journals first, then runs `cos restart <its initiative> manager` from its shell
  (or the hub's `restart`) as the last thing in its turn, and ends the turn.
- The manager restarts only after the owner says yes (its tab closes for a few seconds): it asks
  in one line, journals, then runs `cos restart --manager` (or the hub's `restart`) last in its
  turn.

**Journal:** `HH:MM [global] news: read about specialists starting in their tool's folder`.
