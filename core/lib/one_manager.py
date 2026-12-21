"""One initiative manager per initiative: the hub refuses a second one and closes it.

An initiative manager's hub registers its terminal when it starts (hubtools/base.py). When another
terminal already holds a live registration for the same initiative's manager, this session is the
duplicate: a stack CLI's tab that starts its own manager, a launcher run again by hand, a second
space. Its hub doesn't register, and closes its pane. The first one runs on untouched, wherever it
is. The owner hears of it only when the close fails: one Attention item names the terminal to close.
`cos restart` closes the old terminal before it opens the new one, so a restart is never refused.
"""

from __future__ import annotations

import datetime
from pathlib import Path

import attention
import hub
import hub_spool
from herdr import Herdr, HerdrError

KEY = "duplicate-manager"
SOURCE = "hub"


def live_twin(herdr: Herdr, initiative: str, me: str, pid: int) -> str:
    """The terminal of another live initiative manager of `initiative`, or ""."""
    if not initiative:
        return ""
    live = herdr.snapshot().live
    for address, labels in herdr.labeled(f"cos.role={hub.INITIATIVE_MANAGER}").items():
        if address == me or labels.get("cos.initiative") != initiative or address not in live:
            continue
        other = labels.get("cos.pid", "")
        if other.isdigit() and int(other) != pid and hub_spool.pid_alive(int(other)):
            return address
    return ""


def close(herdr: Herdr, me: str) -> str:
    """Close this terminal: its pane (and its tab, when that is the tab's only pane). Why not, or ""."""
    try:
        found = attention.locate(herdr.snapshot().spaces, me)
        pane = (
            next((t.get("pane") for t in found[1].get("terminals", []) if t.get("terminal") == me), None)
            if found
            else None
        )
        if pane:
            herdr.do("pane.close", {"pane": pane})
        else:
            herdr.do("terminal.kill", {"terminal": me})
    except HerdrError as exc:
        return str(exc)
    return ""


def raise_unclosed(
    home: Path, initiative: str, me: str, twin: str, why: str, now: datetime.datetime | None = None
) -> str:
    """The owner's item when the duplicate could not close itself; its id."""
    raiser = {
        "initiative": initiative,
        "role": attention.IM_ROLE,
        "raised_by_desc": "cos hub",
        "source": SOURCE,
        "hub_home": str(home),
    }
    fields = {
        "key": KEY,
        "kind": "error",
        "title": f"{initiative}: a second initiative manager could not be closed",
        "about": f"Terminal {me} started a second {initiative} initiative manager beside {twin}.",
        "decide": f"Close terminal {me}: hc kill {me}",
        "body": "\n\n".join(
            [
                f"{initiative}'s initiative manager already runs in terminal {twin}. Terminal {me} started "
                "another one; its hub refused it (it has no hub tools and gets no messages) and tried to "
                f"close it, but Herdr said: {why}.",
                f"Close terminal {me} (`hc kill {me}`, or close its pane). The first one keeps running.",
            ]
        ),
    }
    ident, _ = attention.raise_item(attention.queue_dir(home), fields, raiser, now)
    return ident
