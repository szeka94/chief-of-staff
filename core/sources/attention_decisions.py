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

In log mode the source reads decision messages instead, with its own sequence position so a
recipient reading the message cannot prevent the Attention item from being made.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import attention
import dispatch
import instance
from hubtools.message_decisions import raise_decisions
from watch import Signal, Source


class AttentionDecisions(Source):
    every = 120
    home: Optional[Path] = None   # the manager's home; default: $MANAGER_HOME or this repo
    herdr = spool = None          # for an item the dispatcher decides; default: the real ones

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        if instance.message_mode(inst.home) == "log":
            memory["log_seq"] = raise_decisions(
                inst.home, memory.get("log_seq", 0), datetime.now(timezone.utc).astimezone(),
                herdr=self.herdr, spool=self.spool,
            )
            return []
        self._poll_mailboxes(inst.home, memory)
        return []

    def _poll_mailboxes(self, home: Path, memory: dict) -> None:
        queue = attention.queue_dir(home)
        now = time.time()
        first = "made" not in memory
        made = set(memory.get("made", []))
        names = set()
        for name, folder in instance.initiative_managers(home).items():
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
                self._raise_mailbox_decision(home, queue, name, path)
        memory["made"] = sorted(made & names)

    def _raise_mailbox_decision(self, home: Path, queue: Path, name: str, path: Path) -> None:
        try:
            meta = instance.read_entry(path, "outbox")
        except (ValueError, UnicodeDecodeError):
            return
        if meta["kind"] == "decision":
            ident = attention.from_decision(queue, path, name, meta)
            if ident:
                dispatch.run(home, queue, ident, self.herdr, self.spool)
