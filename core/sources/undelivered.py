"""Say which messages to this manager have not reached its session.

A message sent through the hub arrives within seconds. One that is still in the home after WAIT was lost
on the way (core/lib/kept_messages.py), and its sender was told that it is queued:

    IMPORTANT undelivered: report from t5: Ticket 12 is ready → …
"""

from __future__ import annotations

import time
from pathlib import Path

import instance
import kept_messages
from watch import IMPORTANT, Signal, Source

WAIT = 3 * 60  # seconds
ACT = "read_messages shows it whole; its sender was only told that it is queued"


class Undelivered(Source):
    """Say each one once."""

    every = 60
    home: Path | None = None

    def poll(self, memory: dict) -> list:
        """List the messages that are older than WAIT and not said yet."""
        inst = instance.load(self.home)
        mine = f"im.{inst.initiative}" if inst.kind == "initiative" else "manager"
        late = kept_messages.late(inst.parent or inst.home, mine, time.time() - WAIT)
        seen, memory["seen"] = memory.get("seen", []), list(late)
        signals = []
        for name, msg in late.items():
            if name in seen:
                continue
            about = msg["title"] or msg["body"].split("\n", 1)[0][:80]
            signals.append(Signal("undelivered", f"{msg['kind']} from {msg['from']}: {about}", ACT, level=IMPORTANT))
        return signals
