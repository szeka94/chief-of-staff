"""Keep the labels other programs put on a tab's terminals when cos closes the tab and opens it again.

A stack CLI finds its space by a label on one of the space's terminals. When the only one that has it
is the agent's, a restart that opens a new terminal without it makes the space look closed to that CLI,
and one that stops its stack when its space closes then stops a running stack. So a reopened tab gets
the labels its old terminals had. While neither runs, a stand-in tab holds them, so no reader sees a
moment without them. Herdr's own labels and cos's are never carried: each new session sets its own.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator
from typing import Any

from herdr import Herdr, HerdrError, Snapshot

OURS = ("herdr.", "cos.", "attention.", "specialist.")  # each session's own, by prefix
OUR_NAMES = frozenset({"cos", "where"})
STAND_IN = "restarting"  # the tab that holds the labels in between
HOLD = "3600"  # s: longer than any restart; it ends by itself if cos was killed in the middle


def foreign(labels: dict[str, str]) -> dict[str, str]:
    """The labels that are neither Herdr's nor cos's."""
    return {k: v for k, v in labels.items() if v and k not in OUR_NAMES and not k.startswith(OURS)}


def _on(herdr: Herdr, snap: Snapshot, tab: dict[str, Any] | None) -> dict[str, str]:
    """The foreign labels on a tab's live terminals; the first terminal wins."""
    found: dict[str, str] = {}
    for term in snap.live_terminals(tab):
        for key, value in foreign(herdr.labels_of(term["terminal"])).items():
            found.setdefault(key, value)
    return found


def _elsewhere(
    herdr: Herdr, snap: Snapshot, space: dict[str, Any], tab: dict[str, Any], labels: dict[str, str]
) -> bool:
    """Whether another tab of the space shares one of the labels, so the space is still found by it."""
    others = [t for t in space.get("tabs", []) if t["id"] != tab["id"]]
    return any(labels.items() & _on(herdr, snap, other).items() for other in others)


def _stand_in(herdr: Herdr, space: dict[str, Any], folder: str, labels: dict[str, str]) -> str:
    """Open a tab that only holds the labels; its id."""
    before = {t["id"] for t in space.get("tabs", [])}
    spec = {"space": space["id"], "name": STAND_IN, "folder": folder, "focus": False, "argv": ["sleep", HOLD]}
    herdr.do("tab.new", spec)
    snap = herdr.snapshot()
    now = next((s for s in snap.spaces if s["id"] == space["id"]), {})
    made = next(t for t in now.get("tabs", []) if t["id"] not in before and t.get("name") == STAND_IN)
    try:
        for term in made["terminals"]:
            herdr.label(term["terminal"], labels)
    except HerdrError:
        herdr.do("tab.close", {"id": made["id"], "confirmed": True})
        raise
    return str(made["id"])


@contextlib.contextmanager
def kept(herdr: Herdr, where: tuple[str, str], folder: str, say: Callable[[str], None]) -> Iterator[None]:
    """Around closing the tab `where` (space, tab name) and opening it again: its new terminals get the labels.

    A Herdr that fails here is said and never stops the restart. When the tab doesn't come back, the
    stand-in stays: closing it would tell the stack CLI that the space is gone.
    """
    space_name, name = where
    labels: dict[str, str] = {}
    holder = ""
    try:
        snap = herdr.snapshot()
        space, tab = snap.space(space_name), snap.tab(space_name, name)
        if space is not None and tab is not None:
            labels = _on(herdr, snap, tab)
            if labels and not _elsewhere(herdr, snap, space, tab, labels):
                holder = _stand_in(herdr, space, folder, labels)
    except (HerdrError, StopIteration) as exc:
        say(f"could not hold the labels of tab {name} while it reopens ({exc or 'no stand-in tab'})")
    try:
        yield
    finally:
        if labels:
            _pass_on(herdr, where, labels, holder, say)


def _pass_on(
    herdr: Herdr, where: tuple[str, str], labels: dict[str, str], holder: str, say: Callable[[str], None]
) -> None:
    space_name, name = where
    try:
        snap = herdr.snapshot()
        terms = snap.live_terminals(snap.tab(space_name, name))
        if terms:
            herdr.label(terms[0]["terminal"], labels)
            if holder:
                herdr.do("tab.close", {"id": holder, "confirmed": True})
        elif holder:
            say(f"tab {name} did not come back: tab {STAND_IN} keeps the space's labels until it does; close it then")
    except HerdrError as exc:
        say(f"could not carry the labels of tab {name} over ({exc})")
