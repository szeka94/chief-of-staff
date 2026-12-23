"""The keys an `initiative.toml` may have, by the table they stand in, and which unknown ones may be skipped.

A hub runs the code it started with, so after an update it can meet a key that only the newer release knows. It
then reads this file again, as it is on disk now: a key that is listed there is skipped, and the hub says so. One
that isn't listed there either is a slip, and is refused as ever: skipped, a slip of `worker_servers` would open
every tool server to the workers with nobody told.
"""

from __future__ import annotations

import runpy
from collections.abc import Iterable
from pathlib import Path

LOOPS = "loops"
KEYS = {
    "top": (
        "folder", "repos", "space", "space_by", "launcher", "env", "parts", "profiles", "mcp", "harness", "model",
        "view", "board", "worker_servers", LOOPS,
    ),
    "command": (
        "run", "up", "stop", "wait", "tab", "folder", "env", "needs", "health", "logs", "worker_logs",
    ),
    "agent": (
        "launcher", "prompt", "task", "mcp", "tab", "folder", "env", "needs", "resume", "off", "harness", "model",
    ),
    "board": ("tools", "names", "project", "project_arg", "action_arg"),
}  # fmt: skip
# Keys that keep something closed. A new one goes here too: a hub too old to obey it must refuse the file.
PROTECTS = ("worker_servers", "off")


def skipped(table: str, keys: Iterable[str], source: Path = Path(__file__)) -> list[str]:
    """The keys this process doesn't know, and the code on disk does."""
    if not (unknown := [key for key in keys if key not in KEYS[table]]):
        return []
    try:
        now = runpy.run_path(str(source))
        return [key for key in unknown if key in now["KEYS"][table] and key not in now["PROTECTS"]]
    except (OSError, SyntaxError, LookupError):  # an update under way, or a release that keeps its keys elsewhere
        return []
