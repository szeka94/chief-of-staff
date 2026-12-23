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
import plain_text
from watch import IMPORTANT, Signal, Source

WAIT = 3 * 60  # seconds
ACT = "read_messages shows it whole; its sender was only told that it is queued"


class Undelivered(Source):
    """One line for each sender, and another when it sends something urgent."""

    every = 60
    home: Path | None = None

    def poll(self, memory: dict) -> list:
        """List the senders whose messages are older than WAIT and not said yet."""
        inst = instance.load(self.home)
        mine = f"im.{inst.initiative}" if inst.kind == "initiative" else "manager"
        late = kept_messages.waiting(inst.parent or inst.home, mine, before=time.time() - WAIT)
        senders: dict[str, list[dict[str, str]]] = {}
        for msg in late.messages.values():
            senders.setdefault(msg["from"], []).append(msg)
        urgent = {who: sum(msg["kind"] in kept_messages.URGENT for msg in sent) for who, sent in senders.items()}
        said, memory["said"] = memory.get("said", {}), urgent
        lines = [_line(who, sent) for who, sent in senders.items() if who not in said or urgent[who] > said[who]]
        broken = sorted(path.name for path in late.broken)
        known, memory["broken"] = memory.get("broken", []), broken
        if new := [name for name in broken if name not in known]:
            lines.append(f"{len(new)} kept files hold no message: {', '.join(new[:3])}")
        return [Signal("undelivered", plain_text.shown(line), ACT, level=IMPORTANT) for line in lines]


def _line(who: str, sent: list[dict[str, str]]) -> str:
    first = sent[0]
    about = first["title"] or first["body"].split("\n", 1)[0]
    more = f" (and {len(sent) - 1} more)" if len(sent) > 1 else ""
    return f"{first['kind']} from {who}: {about[:120]}{more}"
