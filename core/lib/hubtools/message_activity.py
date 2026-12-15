"""Read initiative-manager activity after the mailboxes retire."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from bus.log import Log


def latest_writes(home: Path, clock: Callable[[], float]) -> dict[str, float]:
    """Find each initiative manager's newest outgoing message timestamp."""
    latest: dict[str, float] = {}
    for row in Log(home / ".signals" / "bus" / "log", clock).read():
        if row["type"] != "message":
            continue
        sender, stamp = row["from"], row["ts"]
        if isinstance(sender, dict) and sender.get("role") == "initiative-manager" and isinstance(stamp, float):
            name = str(sender["initiative"])
            latest[name] = max(latest.get(name, stamp), stamp)
    return latest


def report_times(folder: Path) -> list[float]:
    """Read report modification times, ignoring placeholders and hidden files."""
    return [path.stat().st_mtime for path in (folder / "reports").glob("[!.]*.md") if path.is_file()]
