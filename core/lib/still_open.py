"""Close a part's tab without ending what else is open in it.

The owner's command pane (core/bin/for-owner.py) sits in the manager's own tab and may wait there for
hours, and the owner can split that tab too. Closing the tab would end all of it. So when something in
it runs beside the part's own terminal, only that terminal's pane is closed. The others stay where they
are, and the tab gets another name: cos finds a part's tab by its name, and would close this one next time.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import harness
from herdr import Herdr, HerdrError, Snapshot, at_prompt
from hub_spool import pid_alive
from shown_text import redact

MARK = " · still open"  # the end of such a tab's name
SHOWN = 80  # characters of the owner's command


def for_owner(got: dict[str, Any]) -> str:
    """The command of the owner's pane, when a terminal `hc get` described is one; "" for any other."""
    argv = [str(arg) for arg in (got.get("foreground") or {}).get("argv") or []]
    if not any(Path(arg).name == "for-owner.py" for arg in argv):
        return ""
    command = " ".join(redact(argv[-1]).split())
    return command if len(command) <= SHOWN else command[: SHOWN - 1] + "…"


def _described(herdr: Herdr, terms: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    found = {}
    for term in terms:
        address = str(term["terminal"])
        try:
            found[address] = herdr.get(address)
        except HerdrError:
            found[address] = {}  # can't tell: it counts as running something
    return found


def _hub_runs(got: dict[str, Any]) -> bool:
    """Whether the hub that labelled this terminal still runs in it.

    After a reboot Herdr brings a terminal back as a shell with the labels of the session it lost, and
    the manager starts again beside it: the labels alone don't say which of the two is the manager.
    """
    labels = got.get("labels") or {}
    pid = str(labels.get("cos.pid") or "")
    return bool(labels.get("cos.role")) and not at_prompt(got) and (not pid.isdigit() or pid_alive(int(pid)))


def _own(terms: list[dict[str, Any]], got: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The terminal the tab was opened for: where its hub runs, else an agent's, a hub's old one, the first."""
    labels = {address: one.get("labels") or {} for address, one in got.items()}
    # One with `attention.tab` is another tab's agent: the owner is discussing an item with it here.
    mine = [t for t in terms if not labels[t["terminal"]].get("attention.tab")]
    hubs = [t for t in mine if _hub_runs(got[t["terminal"]])]
    agents = [t for t in mine if harness.is_agent(t.get("app"))]
    labelled = [t for t in mine if labels[t["terminal"]].get("cos.role")]
    others = [t for t in mine if not for_owner(got[t["terminal"]])]
    return next(iter([*hubs, *agents, *labelled, *others]), None)


def _said(address: str, got: dict[str, Any]) -> str:
    if command := for_owner(got):
        return f"the owner's command `{command}` ({address})"
    front = got.get("foreground") or {}
    return f"{front.get('name') or 'a program'} ({address})"


def close(herdr: Herdr, snap: Snapshot, tab: dict[str, Any]) -> list[str]:
    """Close the tab, or only its own terminal's pane when others in it run something: what stays, in words.

    A shell at its prompt is nothing to keep. The rename comes first: were the pane closed and the rename
    lost, the next start would take the tab for the part's and close it.
    """
    terms = snap.live_terminals(tab)
    got = _described(herdr, terms)
    own = _own(terms, got)
    others = {str(t["terminal"]): got[t["terminal"]] for t in terms if t is not own}
    kept = [_said(address, one) for address, one in others.items() if not at_prompt(one)]
    if not kept:
        herdr.do("tab.close", {"id": tab["id"], "confirmed": True})
        return []
    herdr.do("tab.rename", {"id": tab["id"], "name": f"{tab['name']}{MARK}"})
    if own is not None:
        try:
            herdr.do("pane.close", {"pane": own["pane"]})
        except HerdrError:
            with contextlib.suppress(HerdrError):  # its agent still runs: it must be found by its name
                herdr.do("tab.rename", {"id": tab["id"], "name": tab["name"]})
            raise
    return kept


def stays(herdr: Herdr, snap: Snapshot, tab: dict[str, Any]) -> bool:
    """Whether a cleanup must leave this tab: `close` left it, or a command waits for the owner in it."""
    got = _described(herdr, snap.live_terminals(tab)).values()
    left = str(tab.get("name") or "").endswith(MARK) and any(not at_prompt(one) for one in got)
    return left or any(for_owner(one) for one in got)
