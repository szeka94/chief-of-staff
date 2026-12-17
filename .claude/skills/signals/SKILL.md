---
name: signals
description: "The manager's signal watch - how to arm it in the background, what to do with each line when it wakes (act, keep for the briefing, journal, re-arm), how the levels and waits decide when it wakes, how to flush what's waiting at a briefing, and how to add a new source when the owner wants something watched. Use every time the watch exits, before re-arming it, when a line reads `URGENT|IMPORTANT|INFO [tag] kind: … → …`, at every briefing, and when the owner asks to be told about something new."
---

# Signals

The watch keeps the state current so you don't have to look. Sources (one file each: core's
defaults in `core/sources/`, the fork's own in `sources/`) poll what they watch and send only
what's new. Each signal says how long it may wait.
The watch wakes you when the first one is due, and flushes **everything** waiting with it. While
it's quiet it costs nothing.

When the hub's instructions say it delivers or queues signals from the bus, `BUS.md` beside this
file replaces the watch steps below.

## Arm it

If the hub's instructions say it is watching signals, treat messages from `signals` (kind `signals`) as wakes and skip arming and re-arming below.

At session start, and again after every wake, run it **in the background** (the harness wakes you
when it exits):

```bash
python3 core/bin/signals.py --wait
```

- Exit 0 with lines: a wake. Handle them (below), then arm it again.
- Exit 3, "already running": a watch is already armed for this repo. Nothing to do; don't retry.
- Any other exit: read its stderr, fix what you can, tell the owner in one line if you can't.
- Always arm it: core's default sources run in every fork (`ask_owner` brings the questions in
  `asks/` to the briefing), and a command waiting on the owner (the `command-for-owner` skill)
  reports back through it. Offer a first source of your own when the owner mentions something
  they want to hear about.

## Each line

`LEVEL [tag] kind: what happened → what to do`. The tag is the initiative (its folder under
`initiatives/`); no tag means global. **Read `sources/PLAYBOOK.md` for the kind**: it says what
to do and what reaches the owner. Core's own kinds have a skill: `owner_command` the
`command-for-owner` skill; `ask_owner`, `ask_owner_due`, `ask_owner_closed` and
`secrets_no_session` the `ask-owner` skill; `initiative_report`, `initiative_silent`,
`initiative_back` and `initiative_inbox` (initiative managers) are in `docs/GUIDE.md` section 12
and the playbook. `news` (a release changed how you work) is in `core/news/README.md`: read the
note the line names and follow it; a note that brings a hub tool says how to restart. Then, for every line:

1. **Act** if it's yours (the playbook, and the mission's authority test, decide).
2. **Keep it for the briefing** otherwise. Only an outage or work that has stopped interrupts the
   owner now (mission principle 3).
3. **Journal it**: `HH:MM [tag] kind: what you did, or "kept for the briefing"`. The journal is how
   you know you already raised something: never raise the same thing twice unless it changed.
4. **Re-arm** the watch.

**Don't repeat what the owner already saw.** When a line or a report is about work they are doing
themselves in an agent's tab, or an answer they gave there or in Attention, update the records, journal
it and end the turn without a message, or with one short line. In `read_agent`, a `User:` line in their
words, after the brief, shows they were there. Write to them only for what is new to them: a correction,
a problem the agent missed, a decision only they can make. An open Attention item isn't repeated in chat
either, unless it changed or is urgent.

A kind with no playbook section: handle it by its `→ action`, then add the section (what it
means, what to do, what reaches the owner) so the next one is routine.

## Levels and waits

| Level | Wakes you within | For |
|---|---|---|
| urgent | at once | production down, money moving wrongly, a deadline in minutes |
| important | 10 minutes | a decision someone is waiting on, a failure that blocks work |
| info | 1 hour | worth knowing; usually rides along with an earlier wake |

A source can set its own wait (`within`): an email may wait an hour, a meeting in 30 minutes
not. Whatever wakes you, everything pending comes along, urgent first. Lines are never lost: they
wait in `.signals/state.json` while no watch runs, and every line is logged in `.signals/log.jsonl`.

Not every line comes from a source: a local tool can drop one in `.signals/inbox/` (`drop()` in
`core/lib/watch.py`), and the watch takes it within a minute. `core/bin/for-owner.py` reports the
owner's command this way (`owner_command`), and `core/bin/secret.py` a missing login
(`secrets_no_session`).

## At a briefing

In log mode, call `read_messages` at the briefing to take waiting messages, including quiet
reports. Follow the report pointers and journal the work that matters.

Before briefing, flush what's waiting so it's in the picture:

```bash
python3 core/bin/signals.py --flush
```

Handle those lines like a wake (journal them), then brief. It's safe while a watch is running.

## A one-off wait is not a source

To be woken once by one event of your own work (a worker going idle, one pull request's checks
finishing, an initiative's stack coming up), call the hub's `notify_when` and end your turn: the
hub checks it and sends you one message (from `hub`, kind `callback`) when it holds. Never sleep or
loop in a shell for it. A source is for a stream of events that keeps coming.

## Adding a source

When the owner wants to hear about something new ("tell me when a client emails", "watch the
shop's orders"), that's a source:

1. Copy `core/templates/source.py` to `sources/<name>.py` and follow its rules: only what's new,
   a baseline on the first poll, changes not states, a wait chosen by "how long may this wait?",
   read-only with timeouts, raise on failure, no secrets in the file. `core/examples/sources/`
   has two worked examples (a folder drop; a site going down and coming back).
2. Try it twice: `python3 core/bin/signals.py --try <name>` (the first run is the baseline; the
   second shows only what's new). Nothing is saved.
3. Add a section per kind to `sources/PLAYBOOK.md`.
4. Commit both by explicit path, journal `[global] signals: added <name>`, and tell the owner in one
   line what will now reach them and how fast. Restart the watch (stop the running one, arm again)
   so it loads the new source.

**Changing a default source:** `core/sources/<name>.py` is upstream's. Write
`sources/<name>.py` and it replaces the default (an empty file of that name turns it off). Two
sources with the same name otherwise stop the watch with an error.

`python3 core/bin/signals.py --list` shows every source, its interval and its health.

## Your fork's own rules
If `overrides/signals.md` exists in this repo, read it now: it holds this fork's additions to this
skill, and where the two differ, it wins.
