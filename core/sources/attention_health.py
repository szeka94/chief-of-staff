"""Attention health: the owner's Attention panel is failing, or is linked to the wrong place.

A default source, on the manager's side (in an initiative manager's home it does nothing). The panel
(core/herdr/attention/) runs in Herdr, where no agent sees it: when it can't show the list it says
"unknown" there, and writes <home>/attention/.health.json (core/lib/attention.py, read_health).
This source turns that into lines:

    attention_down      (important) the panel has said "unknown" for GRACE seconds: its reason
                        (the panel and the CLI are from different releases, the CLI fails, the
                        queue can't be read) and what to do. Once per episode
    attention_up        (info) it works again, after an attention_down
    attention_mod_link  (info) Herdr's mods/attention links outside this home (a checkout someone
                        is working on: its list is not the owner's) or to a folder that is gone
                        (Herdr runs the panel from memory until it reloads), or its home pointer
                        is wrong. Once per problem

The first poll reports what is wrong already: a new install should hear of a broken panel. A
healthy home, or one with no Herdr, says nothing.
"""

from __future__ import annotations

import datetime
import time
from pathlib import Path
from typing import List, Optional

import attention
import instance
import place
from watch import IMPORTANT, INFO, Signal, Source

GRACE = 120          # s: a panel that is "unknown" this long is down (a restart, a slow first read are not)
CLI = "python3 core/bin/attention.py"


def clock(stamp: float) -> str:
    return datetime.datetime.fromtimestamp(stamp).strftime("%H:%M")


class AttentionHealth(Source):
    every = 60
    home: Optional[Path] = None      # the manager's home; default: $MANAGER_HOME or this repo
    herdr: Path | None = None       # override the place's Herdr home
    now = staticmethod(time.time)

    def poll(self, memory: dict) -> List[Signal]:
        inst = instance.load(self.home)
        if inst.kind != "manager":
            return []
        return self.panel(inst.home, memory) + self.link(inst.home, memory)

    def panel(self, home: Path, memory: dict) -> List[Signal]:
        health = attention.read_health(home)
        now = self.now()
        if health is None or health["state"] == "ok":
            memory.pop("unknown_since", None)
            if memory.pop("down", None) is None:
                return []
            return [Signal("attention_up", "The Attention panel works again",
                           "nothing to do; say so in the briefing if you told the owner it was down", level=INFO)]
        since = health.get("since")
        if not isinstance(since, (int, float)) or isinstance(since, bool):
            since = memory.setdefault("unknown_since", now)       # no time in the file: from when seen
        if "down" in memory or now - since < GRACE:
            return []
        memory["down"] = since
        reason = health.get("reason") or "no reason given"
        if "differ (" in reason:
            action = (f"pull this home (git pull), then `{CLI} install-mod` (relinks and reloads the panel), "
                      f"then `{CLI} install-mod --check`; tell the owner only if it still fails")
        else:
            action = (f"run `{CLI} install-mod --check`; if the link or versions are wrong, `{CLI} install-mod` "
                      f"(relinks and reloads); else fix what the reason names (try `{CLI} list --json`). "
                      "Tell the owner in one line: their Attention list is not showing")
        return [Signal("attention_down", f"The Attention panel has shown \"unknown\" since {clock(since)}: {reason}",
                       action, level=IMPORTANT)]

    def link(self, home: Path, memory: dict) -> list[Signal]:
        """Report a bad link or pointer once, until it is fixed or changes."""
        link = attention.mod_link(home.absolute(), self.herdr or place.current(home).herdr_home)
        if not link["installed"] or link["ours"]:
            memory.pop("link", None)
            return []
        problem = link["pointer_problem"] or link["target"]
        if memory.get("link") == problem:
            return []
        memory["link"] = problem
        what = ("a folder that doesn't exist: Herdr runs the panel from memory until it reloads, then it fails"
                if not link["exists"] else "outside this home (a checkout someone is working on?): "
                "its list is not the owner's")
        text = link["pointer_problem"] or f"Herdr's Attention mod links to {link['target']}, {what}"
        return [Signal("attention_mod_link", text,
                       f"unless someone is trying the panel right now, `{CLI} install-mod` (links it to this home "
                       f"and reloads), then `{CLI} install-mod --check`", level=INFO)]
