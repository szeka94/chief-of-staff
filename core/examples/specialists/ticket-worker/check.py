"""Check that a ticket-worker interface names the project skills a loop worker runs."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path


def load_config(path: Path) -> tuple[str, list[str]]:
    """Require one primary skill and a list of distinct additional skills."""
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or set(config) != {"skill", "additional_skills"}:
        raise ValueError("worker.json needs skill and additional_skills")
    skill, extras = config["skill"], config["additional_skills"]
    if not isinstance(extras, list) or not all(
        isinstance(s, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,62}", s) for s in [skill, *extras]
    ):
        raise ValueError("worker.json: expected lowercase project skill names")
    if len({skill, *extras}) != 1 + len(extras):
        raise ValueError("worker.json: each skill should appear once")
    return skill, extras


def main() -> None:
    """Validate the worker.json supplied by the check runner."""
    load_config(Path(os.environ["COS_INTERFACE"]) / "worker.json")


if __name__ == "__main__":
    main()
