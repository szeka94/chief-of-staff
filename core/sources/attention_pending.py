"""Attention pending: an owner's answer has waited too long for the manager it is for.

A default source, on the manager's side (in an initiative manager's home it does nothing). Every
Attention answer goes to the item's initiative manager, or to the manager (core/lib/attention.py);
to the manager at once when that initiative manager isn't running. When nobody that can take it
runs, the answer waits in `attention/pending/`, and the first manager's hub that may take it
delivers it when its session starts. This source is the backstop for an answer nobody took:

    attention_pending   (important) an answer has waited WAIT seconds: for which item, for whom,
                        whether that manager runs, and what to do. Once per answer

An answer that is delivered leaves pending/, and the source forgets it. A pending file that can't
be read is said once too.
"""

from __future__ import annotations

import datetime
import time
from pathlib import Path
from typing import List, Optional

import attention
import instance
from watch import IMPORTANT, Signal, Source

WAIT = 15 * 60       # s an answer may wait for its manager before the manager hears of it


def since(stamp: str) -> Optional[float]:
    try:
        return datetime.datetime.fromisoformat(stamp).timestamp()
    except (TypeError, ValueError):
        return None


class AttentionPending(Source):
    every = 120
    home: Optional[Path] = None   # the manager's home; default: $MANAGER_HOME or this repo
    herdr = None                  # to tell whether its manager runs; default: the real one
    now = staticmethod(time.time)

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        queue = attention.queue_dir(inst.home)
        waiting = attention.pending(queue)
        said = set(memory.get("said", []))
        now = self.now()
        out: List[Signal] = []
        for entry in waiting:
            if entry["name"] in said:
                continue
            path = Path(entry["path"])
            queued = since(entry.get("queued", "")) if not entry.get("error") else None
            if queued is None:
                try:
                    queued = path.stat().st_mtime
                except OSError:
                    continue
            if now - queued < WAIT:
                continue
            said.add(entry["name"])
            out.append(self.line(inst.home, entry, now - queued))
        memory["said"] = sorted(said & {e["name"] for e in waiting})
        return out

    def line(self, home: Path, entry: dict, age: float) -> Signal:
        if entry.get("error"):
            return Signal("attention_pending", f"a pending Attention answer can't be read: {entry['path']}: "
                          f"{entry['error']}", "read it; the answered item it names is in attention/closed/: "
                          "act on it with the attention-answer skill, then delete the pending file")
        role, ini = entry["for"], entry.get("initiative") or ""
        who = attention.whose(role, ini)
        try:
            record, _ = attention.loads(Path(entry["item"]).read_text(encoding="utf-8"))
            title = record.get("title") or entry["item"]
        except (OSError, ValueError, UnicodeDecodeError):
            title = entry["item"]
        running = self.running(home, role, ini)
        minutes = int(age // 60)
        text = f"The owner's answer to “{title}” has waited {minutes} min for {who}, " + (
            "which runs but hasn't taken it" if running else "which isn't running" if running is False
            else "running or not (Herdr can't tell)")
        if role == attention.IM_ROLE and not running:
            action = (f"your hub takes the answers of an initiative manager that isn't running, and didn't take "
                      f"this one (a session of an older release: `cos restart`). Act on it yourself: the "
                      f"attention-answer skill, step 2 (yours to do, or start {ini}'s manager with it: "
                      f"{attention.start_im(ini)}; the item: {entry['item']}), then delete {entry['path']}")
        elif running:
            action = (f"its session has no hub of this release (restart it: `cos restart`), or no Herdr id; "
                      f"meanwhile relay it yourself (the attention-answer skill; the item: {entry['item']}), "
                      f"then delete {entry['path']}")
        else:
            action = (f"act on it (the attention-answer skill; the item: {entry['item']}), then delete "
                      f"{entry['path']}")
        return Signal("attention_pending", text, action, tag=ini, level=IMPORTANT)

    def running(self, home: Path, role: str, initiative: str) -> Optional[bool]:
        """Whether that manager runs in Herdr; None when Herdr can't tell."""
        import hub
        from herdr import Herdr, HerdrError
        herdr = self.herdr if self.herdr is not None else Herdr()
        try:
            if not herdr.available():
                return None
            d = hub.discover(herdr, home)
        except (HerdrError, OSError, ValueError):
            return None
        found = d.initiative_manager(initiative) if role == attention.IM_ROLE else d.manager()
        return found is not None
