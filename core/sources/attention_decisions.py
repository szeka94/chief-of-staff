"""Attention decisions: every decision an initiative manager sends the manager is also an item in
the owner's Attention list (core/lib/attention.py), without the initiative manager doing anything new.

A default source, on the manager's side: it reads the outbox/ of every initiative that has an
initiative manager, and makes one item for each entry of kind `decision`, keyed on the entry's file,
so it is made once (an item answered or dropped is never made again), and passes the decision
dispatcher (core/lib/dispatch.py) like any other item. The answer goes back through the hub to that
initiative manager, or waits for it in attention/pending/ until it runs.

The first poll is a baseline: what is in the outboxes then was there before this source, and may
be settled long since, so it is remembered, not made. It makes no lines of its own:
initiative_report already brings the decision in. An entry it can't
read is initiative_report's to report. It never changes the outbox.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import List, Optional

import attention
import dispatch
import instance
from watch import Signal, Source


class AttentionDecisions(Source):
    every = 120
    home: Optional[Path] = None   # the manager's home; default: $MANAGER_HOME or this repo
    herdr = spool = None          # for an item the dispatcher decides; default: the real ones

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        queue = attention.queue_dir(inst.home)
        now = time.time()
        first = "made" not in memory
        made = set(memory.get("made", []))
        names = set()
        for name, folder in instance.initiative_managers(inst.home).items():
            box = folder / "outbox"
            if not box.is_dir():
                continue
            for path in sorted(box.glob("*.md")):
                if path.name.startswith("."):
                    continue
                key = f"{name}/{path.name}"
                names.add(key)
                if key in made:
                    continue
                age = now - path.stat().st_mtime
                if age < instance.SETTLE:
                    continue                    # maybe still being written
                made.add(key)
                if first:
                    continue                    # baseline: from before this source, not news
                try:
                    meta = instance.read_entry(path, "outbox")
                except (ValueError, UnicodeDecodeError):
                    continue
                if meta["kind"] == "decision":
                    id = attention.from_decision(queue, path, name, meta)
                    if id:
                        dispatch.run(inst.home, queue, id, self.herdr, self.spool)
        memory["made"] = sorted(made & names)
        return []
