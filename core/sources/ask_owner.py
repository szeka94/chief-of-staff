"""Ask owner: the questions in asks/ reach the owner's briefing, and close once answered.

A default source: core loads core/sources/ first, then the fork's sources/, where a file of the
same name replaces this one (an empty sources/ask_owner.py turns it off). The record and its
fields are in core/lib/asks.py; core/bin/ask.py changes them; the ask-owner skill handles the lines.

    ask_owner         (info) a question not asked yet: it rides into the next briefing, never
                      interrupts
    ask_owner_due     (info) a snooze has ended: ask again; after 3 snoozes, ask whether to drop it
    ask_owner_closed  (info) its done_when check passes, so the answer is recorded: the ask moved
                      to asks/closed/ by itself

At most two questions go out a day. Two differences from core/templates/source.py, both on
purpose: there is no baseline (an ask exists to be asked, so the first poll sends it), and the
source writes back to the ask files it reads: `surfaced` is stamped when a question goes out, and
an answered ask is moved to asks/closed/ (neither under `signals.py --try`). The ask files are the
manager's own git-tracked records, so what was asked survives a lost `.signals/` and follows the
fork to another machine.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

import asks
from backup_ask import is_seeded_backup_ask
from watch import INFO, Signal, Source

PER_DAY = 2


class AskOwner(Source):
    every = 300
    home: Optional[Path] = None   # the repo; default: $MANAGER_HOME or the repo this file is in

    def poll(self, memory: dict) -> List[Signal]:
        home = self.home or asks.default_home()
        on = asks.today()
        open_asks = asks.open_asks(home)          # a broken ask file raises: fail loudly
        sent_today = sum(1 for a in open_asks + asks.closed_asks(home) if a.get("surfaced") == on)

        signals: List[Signal] = []
        for ask in open_asks:
            guidance = (
                "ask-owner/BACKUP.md and the ask-owner skill"
                if is_seeded_backup_ask(ask)
                else "the ask-owner skill"
            )
            how = f"`python3 core/bin/ask.py done|snooze|drop {ask['id']}` ({guidance})"
            if asks.done_passes(home, ask):
                if not self.dry_run:
                    asks.close(home, ask, "done", on=on)
                signals.append(Signal(
                    "ask_owner_closed",
                    f"{ask['id']}: answered, its check passes; moved to asks/closed/",
                    "journal it and commit asks/ (the ask-owner skill)", level=INFO))
                continue
            kind = asks.to_surface(ask, on)
            if not kind or sent_today >= PER_DAY:
                continue
            text = f"{ask['id']}: {ask['question']}"
            if kind == "due" and ask["snoozes"] >= asks.DROP_AFTER:
                text += f" · snoozed {ask['snoozes']} times: ask whether to drop it"
            text += f" · recommended: {ask['recommended']}"
            signals.append(Signal(
                "ask_owner" if kind == "new" else "ask_owner_due", text,
                f"put it under Questions for you in the next briefing; the reply maps to {how}",
                level=INFO))
            if not self.dry_run:
                ask["surfaced"] = on
                asks.save(home, ask)
            sent_today += 1
        return signals
