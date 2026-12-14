"""Initiative reports: what each initiative manager writes in its outbox/ reaches the manager, once.

A default source, on the manager's side: it reads the outbox/ of every initiative that has an
initiative manager (`initiatives/<i>/manager.toml` with kind = "initiative"; the entry format is in
core/lib/instance.py). With none it does nothing, and in an initiative manager's own home it does
nothing either. A file of the same name in sources/ replaces it.

    initiative_report  (important) an escalation, or a decision for the owner; the hub has
                                   usually pushed it into the session already, and then no line
                       (info)      a report: the initiative manager's event stream, low priority.
                                   The hub never pushes one (instance.QUEUED), so this line is how
                                   it arrives: it rides along with the next wake or briefing, and
                                   alone waits REPORT_WAIT

Like ask_owner, there is no baseline: an outbox entry exists to be read, so the first poll passes
on what is there (except entries older than a week: a new initiative manager, or a lost
.signals/). The source never changes the outbox. An entry it can't read still becomes a line,
saying what is wrong with it, so nothing an initiative manager sends is lost.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import List, Optional

import instance
from watch import IMPORTANT, INFO, Signal, Source

REPORT_WAIT = 8 * 3600   # a report rides along with another wake or the briefing; alone, it waits a working day

ACTIONS = {
    "escalation": "read it now; act within your authority, or bring it to the owner",
    "decision": "read it; it is in the owner's Attention list too; put it to them in the next briefing "
                "with the recommendation, and record an answer they give in chat with the hub's answer tool",
    "report": "read it; fold it into the picture (the initiative manager keeps its state.md)",
}


class InitiativeReports(Source):
    every = 120
    home: Optional[Path] = None   # the manager's home; default: $MANAGER_HOME or this repo

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager" or instance.message_mode(inst.home) == "log":
            return []
        managers = instance.initiative_managers(inst.home)
        now = time.time()
        signals: List[Signal] = []
        for name, folder in managers.items():
            box = folder / "outbox"
            for path in instance.unseen(box, memory.setdefault(name, {}), now):  # raises if missing
                try:
                    entry = instance.read_entry(path, "outbox")
                except (ValueError, UnicodeDecodeError) as exc:
                    signals.append(Signal(
                        "initiative_report", f"unreadable outbox entry {path}: {exc}",
                        "read it as it is, and tell its initiative manager (a task in its inbox/) "
                        "how to fix its format", tag=name, level=IMPORTANT))
                    continue
                kind = entry["kind"]
                other = "" if entry["initiative"] == name else f" (says initiative {entry['initiative']})"
                queued = kind in instance.QUEUED["outbox"]
                signals.append(Signal(
                    "initiative_report", f"{kind}: {entry['title']}{other} · {path}", ACTIONS[kind],
                    tag=name, level=INFO if queued else IMPORTANT, within=REPORT_WAIT if queued else None))
        for gone in set(memory) - set(managers):     # no initiative manager there any more
            del memory[gone]
        return signals
