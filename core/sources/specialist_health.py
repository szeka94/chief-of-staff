"""Refresh approved interfaces and report changes in specialist availability."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

import paths
from specialists import interface, registry, store
from watch import IMPORTANT, INFO, Signal, Source


class SpecialistHealth(Source):
    """Watch owner-approved specialist interfaces in the selected home's scope."""

    home: Path | None = None

    def poll(self, memory: dict[str, bool]) -> list[Signal]:
        """Emit only the first failure and the first recovery of each spell."""
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        user = paths.user_home(os.environ)
        run = None if self.dry_run else registry.Run(interface.run_process, at, user)
        return changes(self.home or paths.ROOT, memory, run=run, user_home=user)


def changes(home: Path, memory: dict[str, bool], *, run: registry.Run | None, user_home: Path) -> list[Signal]:
    """Check availability against the last poll; a missing runner keeps records read-only."""
    root, scope = store.health_scope(home)
    signals = []
    current = {}
    for ref, name in registry.approved_instances(root, scope):
        key = f"{'owner' if ref.is_owner else 'initiative'}/{ref.label}/{name}"
        available = registry.availability(root, ref, name, run_check=run, user_home=user_home)
        current[key] = available.ok
        if available.ok == memory.get(key, True):
            continue
        label = f"{ref.label} · {name}"
        if available.ok:
            signals.append(Signal("specialist_back", f"{label}: available again", tag=ref.initiative, level=INFO))
        else:
            action = f"See {available.task}" if available.task else "Review the specialist's onboarding and interface"
            signals.append(
                Signal(
                    "specialist_suspended", f"{label}: {available.reason}", action, tag=ref.initiative, level=IMPORTANT
                )
            )
    memory.clear()
    memory.update(current)
    return signals
