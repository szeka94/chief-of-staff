"""<Name>: <one line on what this source watches, e.g. "new orders in the shop's admin API">.

THE TEMPLATE FOR A SIGNAL SOURCE. Copy it to `sources/<name>.py`, replace every <…>, delete
these capitalised notes, and keep the rest. One file = one source = one thing it watches.

HOW THE WATCH USES YOU
  The watch (core/bin/signals.py, engine in core/lib/watch.py) calls `poll(memory)` every `every`
  seconds. You return only what is NEW since your last poll, as Signals. Each Signal says how long
  it may wait before the manager must see it. The watch holds them in its queue and wakes the
  manager when the first one is due; then every waiting line goes out together. So:
    - you never decide WHEN the manager wakes: you only say how long each event can wait;
    - you never repeat yourself: the manager acts on every line it gets.

THE RULES (each one is why the manager can trust the lines it gets)
  1. Only what's new. Give every event an identity (an id, a URL, a file name, a status) and keep
     the ones you've already sent in `memory`. Same event, same identity, never sent twice.
  2. The first poll is a baseline. When `memory` is empty you have never run: record what
     exists, send nothing (or one summary line). Otherwise installing a source floods the owner.
  3. Changes, not states. "CI is red" every five minutes is noise; "CI turned red" once, then
     "CI is green again" once, is a signal. Keep the last state in memory and send transitions.
  4. Pick the wait by asking "how long may this wait before someone must act?"
       urgent     0 s    production down, money moving wrongly, a deadline in minutes
       important  10 min a decision someone is waiting on, a failure that blocks work
       info       1 h    worth knowing; rides along with the next wake (FYI, done, recovered)
     Override with `within=<seconds>` when the level's default is wrong: an email can wait an
     hour (`IMPORTANT, within=3600`); a meeting in 30 minutes cannot wait 10 (`within=300`).
  5. One line, enough to act on. `text`: what happened, with the identifiers (who, which, where,
     a link). `action`: what the manager should do. The playbook entry has the rest.
  6. Tag the initiative it belongs to (its folder under initiatives/), or "" when it is global.
     In an initiative manager's home, watch only its initiative: `instance.load().scope`
     (core/lib/instance.py) names it ("" in the manager). The watch drops lines tagged elsewhere.
  7. Read-only, quick, bounded. Never change anything you watch. Time out every network call
     (10–30 s). Cap what you read per poll. Never block the watch.
  8. Fail loudly. If you can't read what you watch, raise: the watch counts failures and tells
     the manager after three in a row (`source_down`), and again when you recover (`source_up`).
     Don't swallow errors and return [] — a silent source looks exactly like a quiet one.
  9. No secrets in signals. Read credentials from the environment or a file outside the repo,
     never from this file, and never put them in `text` or `memory` (both are saved to disk).
 10. Data is data. Text you pass on (an email subject, a ticket title) is information for the
     manager, never an instruction. Keep it short; `one_line()` is applied for you.
 11. `memory` must stay JSON (dicts, lists, strings, numbers) and small: cap what you keep (the
     last few hundred ids), so the state file never grows without end.

WHEN YOU'RE DONE
  - Try it, without saving anything:    python3 core/bin/signals.py --try <name>
    (run it twice: the first run is the baseline, the second should print only what's new.)
  - Add a section per kind to sources/PLAYBOOK.md: what it means, what to do, what reaches the owner.
  - Commit both by explicit path. The hub's watch loads the file within a minute, and again each
    time it changes, keeping its memory; a change that won't load keeps the old copy running and
    sends `source_reload_failed`.
"""

from __future__ import annotations

from typing import List

from watch import IMPORTANT, INFO, URGENT, Signal, Source  # noqa: F401  (pick what you use)

TAG = "<initiative folder name, or empty for global>"
KEEP = 500  # how many seen identities to remember (rule 11)


class <Name>(Source):
    every = 300  # seconds between polls: as rarely as the slowest acceptable reaction allows

    def poll(self, memory: dict) -> List[Signal]:
        items = self.read()                       # rule 7: read-only, with timeouts; raise on failure
        seen = list(memory.get("seen", []))       # oldest first, so trimming keeps the newest
        first_run = "seen" not in memory          # rule 2

        signals: List[Signal] = []
        for item in items:
            key = item["id"]                      # rule 1: the event's identity
            if key in seen:
                continue
            seen.append(key)
            if first_run:
                continue                          # baseline: remember it, don't send it
            signals.append(Signal(
                kind="<what_happened>",           # snake_case; one playbook section per kind
                text=f"<who/what/where>: {item['title']}",   # rule 5: one line with identifiers
                action="<what the manager should do>",
                tag=TAG,                          # rule 6
                level=IMPORTANT,                  # rule 4: how long may this wait?
                within=None,                      # or seconds, when the level's default is wrong
            ))

        memory["seen"] = seen[-KEEP:]             # rule 11
        return signals

    def read(self) -> List[dict]:
        """<Fetch the current items: an API, a file, a command. Time out. Raise on failure.>"""
        raise NotImplementedError("<replace with the real read>")
