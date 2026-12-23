"""Say once a day what a Codex worker lacks that a Claude worker has.

A default source, in each initiative manager's home. It runs `core/lib/codex_check.py` on its own (a
launcher and its tool servers can take minutes) and reads the result on a later poll. Quiet while all
is well, and for an initiative that never had a Codex worker or is closed to them. Lines:

    IMPORTANT codex_parity: skills only Claude has: ship → …
    INFO codex_parity: board: new tools: archive, merge → …

What stays wrong is said again only when it changes, or after a week.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import codex_check
import codex_home
import instance
import launcher_servers
import own_repos
import paths
from watch import IMPORTANT, INFO, Signal, Source

DAY = 86400.0
AGAIN = 7 * DAY
LATE = 3600.0  # a check that took longer than this died
FIX = 'fix what is wrong, or tell the manager; docs/GUIDE.md, "Choosing a worker"'


class CodexParity(Source):
    """Start the check once a day and pass on what it found."""

    every = 600
    home: Path | None = None
    clock = staticmethod(time.time)
    start = staticmethod(codex_check.start)

    def poll(self, memory: dict) -> list:
        """Read a finished check, or start the day's."""
        inst = instance.load(self.home)
        if inst.kind != "initiative" or not self._used(inst):
            return []
        now, path = self.clock(), codex_check.result(paths.machine()[1], inst.initiative)
        done = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"when": 0.0}
        if not self.dry_run and now - max(done["when"], memory.get("started", 0.0)) > DAY:
            memory["started"] = now
            self.start(inst.parent, inst.initiative)
        if done["when"] <= memory.get("read", 0.0):
            started = memory.get("started", now)
            if done["when"] < started and now - started > LATE and memory.get("late") != started:
                memory["late"] = started
                why = "the check started but left no result"
                return [Signal("codex_parity", why, FIX, level=IMPORTANT)]
            return []
        memory["read"] = done["when"]
        return [*self._wrong(done["wrong"], memory, now), *self._new(done["offered"], memory)]

    @staticmethod
    def _used(inst: instance.Instance) -> bool:
        """Whether this initiative has Codex workers, or a tool list for them."""
        try:
            own_repos.closed_to_codex(inst.parent, inst.initiative)
        except ValueError:
            return False
        homes = paths.machine()[1] / codex_home.HOME / inst.initiative
        return homes.is_dir() or (inst.home / launcher_servers.LIST).is_file()

    @staticmethod
    def _wrong(wrong: list, memory: dict, now: float) -> list:
        if not wrong or (wrong == memory.get("wrong") and now - memory.get("said", 0.0) < AGAIN):
            memory["wrong"] = wrong
            return []
        memory.update(wrong=wrong, said=now)
        return [Signal("codex_parity", line, FIX, level=IMPORTANT) for line in wrong]

    @staticmethod
    def _new(offered: dict, memory: dict) -> list:
        """The tools a server didn't have the last time it answered."""
        known = memory.setdefault("offered", {})
        lines = []
        for name, tools in offered.items():
            if tools and (new := sorted(set(tools) - set(known.get(name, tools)))):
                lines.append(f"{name}: new tools: {', '.join(new)}")
            if tools:
                known[name] = tools
        act = f"a Codex worker gets them only when {launcher_servers.LIST} lists them"
        return [Signal("codex_parity", line, act, level=INFO) for line in lines]
