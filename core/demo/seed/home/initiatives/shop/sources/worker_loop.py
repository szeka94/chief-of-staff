"""Publish changes in the demo shop's configured loop."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

if TYPE_CHECKING:
    from loops import LoopState


class _Request(TypedDict):
    config: dict[str, str]
    bookmark: LoopState | None
    now: float


def poll(request: _Request, env: Mapping[str, str]) -> list[dict[str, object]]:
    """Use the configured read-only probe, keeping the last transition on the bus."""
    loops = import_module("loops")

    config = request["config"]
    home = Path(config["home"])
    scope, entries = loops.configured(home)
    name = "worker_loop"
    entry = entries[name]
    before = request["bookmark"] or {"issue": "", "starting_since": None}
    now = request["now"]
    status = loops.Probes(home, env).status(name, entry)
    kind, after = loops.change(status, before, now=now, waiting_after=entry.waiting_after)
    lines: list[dict[str, object]] = []
    if kind:
        description = {
            "loop_waiting": "is waiting",
            "loop_off": "is off unexpectedly",
            "loop_back": "is running again",
        }[kind]
        lines.append(
            {
                "key": f"{name}-{now}",
                "kind": kind,
                "text": f"{name} {description}",
                "level": "info" if kind == "loop_back" else "important",
                "facts": {"initiative": scope},
            }
        )
    return [*lines, {"bookmark": after}]


def main() -> None:
    """Run either the bus poll or the local status probe specified by the initiative."""
    if len(sys.argv) > 1:
        path, name = sys.argv[1:]
        sys.stdout.write(json.loads(Path(path).read_text(encoding="utf-8"))[name] + "\n")
        return
    request = json.load(sys.stdin)
    sys.path.insert(0, str(Path(request["config"]["root"]) / "core/lib"))
    for row in poll(request, os.environ):
        sys.stdout.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
