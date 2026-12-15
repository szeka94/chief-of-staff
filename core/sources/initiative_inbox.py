"""Initiative inbox: a task or ticket the manager drops in an initiative manager's inbox/ wakes it.

A default source, on the initiative manager's side: it runs only in its home (manager.toml
[instance] kind = "initiative"; a manager's own inbox/ is something else, and is left alone). The
entry format is in core/lib/instance.py. The manager writes the file, then may nudge its tab too.

    initiative_inbox  (important) a new task or ticket from the manager

No baseline, like initiative_reports: an entry exists to be acted on (entries older than a week
are taken as read on the very first poll). The source never changes inbox/; the initiative
manager journals what became of each entry. An entry it can't read still becomes a line, saying
what is wrong with it.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import List, Optional

import instance
from watch import IMPORTANT, Signal, Source

ACTIONS = {
    "task": "read it and do it, or say in your outbox why not; journal what became of it",
    "ticket": "read it and file it on the board in the board's own format; journal the ticket number",
}


class InitiativeInbox(Source):
    every = 60
    home: Optional[Path] = None   # the initiative manager's home; default: $MANAGER_HOME or this repo

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "initiative" or instance.message_mode(inst.parent or inst.home) == "log":
            return []
        signals: List[Signal] = []
        for path in instance.unseen(inst.home / "inbox", memory, time.time()):
            try:
                entry = instance.read_entry(path, "inbox")
            except (ValueError, UnicodeDecodeError) as exc:
                signals.append(Signal(
                    "initiative_inbox", f"unreadable inbox entry inbox/{path.name}: {exc}",
                    "read it as it is and do what it asks; tell the manager in your outbox how to fix its format",
                    tag=inst.initiative, level=IMPORTANT))
                continue
            signals.append(Signal(
                "initiative_inbox", f"{entry['kind']}: {entry['title']} · inbox/{path.name}",
                ACTIONS[entry["kind"]], tag=inst.initiative, level=IMPORTANT))
        return signals
