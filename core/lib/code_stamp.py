"""A stamp of the framework's Python, to tell when a running process's code changed under it.

A long-running process (the hub, core/bin/cos-mcp.py) imports some modules at its start and others
later, from disk. When the checkout moves in between, it runs a mix: 12-21, #117 added
`hubtools/specialist_setup.py`, and every running hub failed each tool call with an ImportError,
the new file asking the old `specialist_launch` in memory for a name only the new one has.

The stamp covers every `.py` in `core/lib` and `core/bin` by path, size and mtime, so a file added,
removed, rewritten or copied in with an older mtime all change it. Taking one costs a few
milliseconds. The hub takes it at its start, publishes it on its terminal, and compares it
before each tool call; `cos hub-check` compares the published one with the checkout.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

AREAS = ("lib", "bin")  # under core/: what a process of the framework imports


def digest(code: Path) -> str:
    """The stamp of the checkout at `code`: "" when it has no framework Python there."""
    found = []
    for area in AREAS:
        for path in (code / "core" / area).rglob("*.py"):
            try:
                st = path.stat()
            except OSError:  # removed while we looked: the next stamp differs anyway
                continue
            found.append(f"{path.relative_to(code)}\0{st.st_size}\0{st.st_mtime_ns}")
    if not found:
        return ""
    return hashlib.sha256("\n".join(sorted(found)).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Stamp:
    """The code a process started with."""

    code: Path
    digest: str

    @classmethod
    def take(cls, code: Path) -> Stamp:
        """Stamp the checkout now."""
        return cls(code, digest(code))

    def moved(self) -> bool:
        """Whether the checkout's Python changed since the stamp was taken."""
        return digest(self.code) != self.digest
