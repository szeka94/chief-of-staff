"""PM reports: what each initiative PM writes in its outbox/ reaches the manager, once.

A default source, on the manager's side: it reads the outbox/ of every PM listed in manager.toml
[pms] (the entry format is in core/lib/instance.py). With no PMs listed it does nothing; in a PM's
own home it does nothing either. A file of the same name in sources/ replaces it.

    pm_report  (important) an escalation or a decision for the owner
               (info)      a report

Like ask_owner, there is no baseline: an outbox entry exists to be read, so the first poll passes
on what is there (except entries older than a week: a PM listed for the first time, or a lost
.signals/). The source never changes a PM's folder. An entry it can't read still becomes a line,
saying what is wrong with it, so nothing a PM sends is lost.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import List, Optional

import instance
from watch import IMPORTANT, INFO, Signal, Source

ACTIONS = {
    "escalation": "read it now; act within your authority, or bring it to the owner",
    "decision": "read it; put it to the owner in the next briefing with the PM's recommendation, "
                "and send the answer back as a task in the PM's inbox/",
    "report": "read it; fold it into the picture (the PM keeps the initiative's state.md)",
}


class PmReports(Source):
    every = 120
    home: Optional[Path] = None   # the manager's home; default: $MANAGER_HOME or this repo

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        now = time.time()
        signals: List[Signal] = []
        for name, pm_home in sorted(inst.pms.items()):
            box = pm_home / "outbox"
            for path in instance.unseen(box, memory.setdefault(name, {}), now):  # raises if missing
                try:
                    entry = instance.read_entry(path, "outbox")
                except (ValueError, UnicodeDecodeError) as exc:
                    signals.append(Signal(
                        "pm_report", f"unreadable outbox entry {path}: {exc}",
                        "read it as it is, and tell the PM (a task in its inbox/) how to fix its format",
                        tag=name, level=IMPORTANT))
                    continue
                kind = entry["kind"]
                other = "" if entry["initiative"] == name else f" (says initiative {entry['initiative']})"
                signals.append(Signal(
                    "pm_report", f"{kind}: {entry['title']}{other} · {path}", ACTIONS[kind],
                    tag=name, level=INFO if kind == "report" else IMPORTANT))
        for gone in set(memory) - set(inst.pms):     # a PM no longer listed: forget it
            del memory[gone]
        return signals
