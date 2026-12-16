"""Initiative stack: a stack that runs without its initiative manager.

A default source, on the manager's side (in an initiative manager's home it does nothing), for every
initiative whose space a stack builds (`space_by` in initiative.toml) and that has a `manager` part:

    stack_unattended  (important) the `space_by` part runs and the initiative manager doesn't: it
                      was seen running and has ended, or the stack has run ALONE seconds without
                      one. Once per spell
    stack_attended    (info) that spell is over: the initiative manager runs again, or the stack
                      stopped too

Running is what `cos status` says (core/bin/cos.py `state`): the part's `up` check for the stack,
and for the initiative manager a live terminal in its tab, or below an Attention item where Discuss
moved it. Herdr forgets an ended terminal's labels, so a session that lived between two polls (one
Discuss started and something ended) is caught by ALONE, not by having been seen.
Without Herdr, or when it can't say, nothing is decided.
"""

from __future__ import annotations

import io
import subprocess
import time
from pathlib import Path

import initiative as ini_lib
import instance
import place
from herdr import Herdr, HerdrError
from hubtools.base import cos_cli
from watch import IMPORTANT, INFO, Signal, Source

ALONE = 10 * 60  # s a stack may run without its initiative manager before the manager hears of it


class InitiativeStack(Source):
    """Say when a stack that builds its space runs without its initiative manager, and when that ends."""

    every = 120
    home: Path | None = None  # the manager's home; default: $MANAGER_HOME or this repo
    herdr = None  # default: the real one
    now = staticmethod(time.time)

    def poll(self, memory: dict) -> list[Signal]:
        """Every such initiative's change since the last poll."""
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        stacks = [
            ini
            for ini in (ini_lib.load(inst.home, n) for n in ini_lib.names(inst.home))
            if not ini.problems and ini.space_by and ini_lib.MANAGER in ini.parts
        ]
        for gone in set(memory) - {ini.name for ini in stacks}:
            del memory[gone]
        if not stacks:
            return []
        herdr = self.herdr if self.herdr is not None else Herdr(place.current(inst.home))
        try:
            if not herdr.available():
                return []
            snap = herdr.snapshot()
        except HerdrError:
            return []
        cos = cos_cli.Cos(inst.home, herdr=herdr, out=io.StringIO(), child_out=subprocess.DEVNULL)
        out: list[Signal] = []
        for ini in stacks:
            try:
                manager = cos.state(ini, ini.parts[ini_lib.MANAGER], snap)[0]
            except HerdrError:
                continue
            if manager == cos_cli.UNKNOWN:
                continue
            stack = cos.state(ini, ini.parts[ini.space_by], snap)[0] == cos_cli.RUNNING
            signal = self.step(ini, memory.setdefault(ini.name, {}), manager=manager == cos_cli.RUNNING, stack=stack)
            if signal:
                out.append(signal)
        return out

    def step(self, ini: ini_lib.Initiative, mem: dict, *, manager: bool, stack: bool) -> Signal | None:
        """One initiative's poll: its memory moved on, and the signal that change makes, if any."""
        name, by = ini.name, ini.space_by
        if manager or not stack:
            said = mem.get("said")
            mem.clear()
            if manager:
                mem["seen"] = True
            if not said:
                return None
            why = "its initiative manager runs again" if manager else f"{by} stopped too"
            return Signal("stack_attended", f"{name}: {why}", tag=name, level=INFO)
        if mem.get("said"):
            return None
        now = self.now()
        alone = mem.setdefault("alone", now)
        if mem.get("seen"):
            what = f"{name}'s initiative manager ended while its {by} stack still runs"
        elif now - alone >= ALONE:
            what = f"{name}'s {by} stack has run {int((now - alone) // 60)} min without its initiative manager"
        else:
            return None
        mem["said"] = True
        return Signal(
            "stack_unattended",
            what,
            f"start it again (cos run {name} manager --light: the stack stays as it is); what the "
            f"owner had typed to it may be lost",
            tag=name,
            level=IMPORTANT,
        )
