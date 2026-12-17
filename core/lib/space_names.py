"""Keep the name of an initiative's space, which cos and the hub find it by.

Herdr calls a space nobody named after the repo its first tab's terminal is in. A stack CLI can build
one that way: it has the right name until its first tab closes, and then the next tab's folder names it.
"""

from __future__ import annotations

import json
from typing import Any

from herdr import Herdr, Snapshot


def settled(herdr: Herdr, name: str, snap: Snapshot) -> Snapshot:
    """Store `name` on the space it finds, when nobody gave that space one. The snapshot to go on with."""
    space = snap.space(name)
    if space is None or herdr.given_name(space["id"]) != "":
        return snap
    herdr.do("space.rename", {"id": space["id"], "name": name})
    return herdr.snapshot()


def twin_hint(herdr: Herdr, twin: dict[str, Any], name: str, maker: str) -> str:
    """Say what to do about a space open on an initiative's folder that isn't called `name`."""
    if herdr.given_name(twin["id"]) == "":  # its name changes with its tabs: never one to configure
        args = json.dumps({"id": twin["id"], "name": name}, ensure_ascii=False)
        return (
            f"Nobody named that space: Herdr calls it after its first tab. If it is the initiative's, "
            f"name it: herdr-app do space.rename '{args}'"
        )
    return (
        f"If a stack CLI builds it under that name, set "
        f'space = "{twin.get("name")}" and space_by = "{maker}" in initiative.toml'
    )
