"""The window's list of specialists: every class, what it does, and what it takes in one home."""

from __future__ import annotations

from pathlib import Path
from typing import TypedDict

from . import manifest, registry, store
from .manifest import SpecialistClass
from .store import HomeRef

RUN, ATTENTION, SETUP = "run", "attention", "setup"


class Row(TypedDict):
    """One class as the list shows it."""

    name: str
    summary: str
    kind: str  # job | skills | standing | background | broken
    state: str  # registry's state in the home asked about ("" when none was)
    reason: str  # what stands in the way, in plain words ("" when ready)
    task: str  # the brief that asks for the home's interface, when one was recorded
    action: str  # run | setup | attention | "" (nothing to click)
    setup: bool  # the class ships a setup skill: Set up can (re)write a home's interface
    ready_in: list[str]  # the homes it is ready in now, by label


def _kind(cls: SpecialistClass | None) -> str:
    if cls is None:
        return "broken"
    if cls.mode == "skills":
        return "skills"
    if cls.lifetime == "standing":
        return "standing"
    return "background" if cls.output_schema else "job"


def _action(kind: str, state: str, *, setup: bool) -> str:
    """The row's button: Run, Set up, Open in Attention, or none.

    Run opens a job (a background or standing class is started otherwise); Set up writes what a home
    lacks, when the class ships a skill for it.
    """
    if state == registry.READY and kind == "job":
        return RUN
    if state in (registry.SETUP, registry.CHECK) and setup:
        return SETUP
    return ATTENTION if state == registry.APPROVAL else ""


def rows(home: Path, ref: HomeRef | None, *, run: registry.Run, user_home: Path) -> list[Row]:
    """Every class in the store, with its state in `ref` (checked again when stale) and where it is ready.

    The other homes are read as they stand: no check runs for them.
    """
    homes = (HomeRef.owner(), *store.initiative_refs(home))
    result = []
    for name in sorted(p.parent.name for p in store.classes_dir(home).glob("*/specialist.toml")):
        loaded = manifest.load(store.class_dir(home, name))
        kind = _kind(loaded.specialist)
        setup = bool(loaded.specialist and loaded.specialist.interface.setup)
        state = reason = task = ""
        if ref is not None:
            available = registry.availability(home, ref, name, run_check=run)
            state, reason, task = available.state, available.reason, available.task
        ready = [h.label for h in homes if registry.availability(home, h, name, user_home=user_home).ok]
        result.append(
            Row(
                name=name,
                summary=loaded.specialist.summary if loaded.specialist else "; ".join(loaded.problems),
                kind=kind,
                state=state,
                reason=reason,
                task=task,
                action=_action(kind, state, setup=setup),
                setup=setup,
                ready_in=ready,
            )
        )
    return result
