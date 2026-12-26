"""A space an initiative's stack built (`space_by`), closed by `cos stop` once nothing needs it.

The stack's own tabs stay in its space after it stops, shells back at their prompt; a space cos
made needs none of this (Herdr closes it when stop closes its last tab). docs/design/cos-cli.md.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import attention
import harness
import still_open
from herdr import Herdr, Snapshot
from initiative import Initiative, Part


def close(herdr: Herdr, ini: Initiative, stopped: Callable[[Part, Snapshot], bool], say: Callable[[str], None]) -> None:
    """Close the space once every part is stopped and only shells at their prompt are left in it.

    Never with an agent in it, a terminal Discuss moved there, or a shell running something; it
    says which, when one stops it.
    """
    if not ini.space_by or not herdr.available():
        return
    snap = herdr.snapshot()
    space = snap.space(ini.space)
    if space is None or not all(stopped(p, snap) for p in ini.parts.values()):
        return
    why = in_use(herdr, snap, space)
    if why:
        say(f"{ini.name}: left space {ini.space} open: {why}")
        return
    herdr.do("space.close", {"id": space["id"], "confirmed": True})
    say(f"{ini.name}: every part stopped; closed space {ini.space} (only shells were left)")


def in_use(herdr: Herdr, snap: Snapshot, space: dict[str, Any]) -> str:
    """Say why a space mustn't be closed, or "".

    An agent, a terminal Discuss moved, or a shell running something (a dev server, a build:
    closing would end it) is in it.
    """
    for tab in space.get("tabs", []):
        where = tab.get("name") or tab.get("id")
        for term in snap.live_terminals(tab):
            address = term.get("terminal") or ""
            labels = herdr.labels_of(address) if address else {}
            if harness.is_agent(snap.live[address].get("agent")) or term.get("app") or labels.get("cos.role"):
                return f"an agent runs in tab {where} ({address})"
            if labels.get("attention.tab") or labels.get(attention.RESUMED):
                return f"Discuss put {address} in tab {where}"
            if still_open.for_owner(herdr.get(address)):
                return f"a command for the owner is in tab {where} ({address})"
            running = herdr.busy(address)
            if running:
                return f"{running} runs in tab {where} ({address})"
    return ""
