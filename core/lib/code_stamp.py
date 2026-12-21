"""A stamp of the framework's Python, to tell when a running process's code changed under it.

A long-running process (the hub, core/bin/cos-mcp.py) imports some modules at its start and others
later, from disk. When the checkout moves in between, it runs a mix: 12-21, #117 added
`hubtools/specialist_setup.py`, and every running hub failed each tool call with an ImportError,
the new file asking the old `specialist_launch` in memory for a name only the new one has.

The stamp covers every `.py` in `core/lib` and `core/bin` by path, size and mtime, so a file added,
removed, rewritten or copied in with an older mtime all change it. Taking one costs a few
milliseconds. The hub takes it at its start and publishes it on its terminal; `cos hub-check`
compares the published one with the checkout.

The hazard is a late import only: code already in memory keeps working after an update. So the
hub installs `guard`, an import finder that, once the stamp has changed, refuses to load a
framework module that isn't loaded yet, with a message that says what to do. Tools that use only
loaded code keep working; one that needs new code fails with that message, never a mix.
"""

from __future__ import annotations

import hashlib
import importlib.abc
import importlib.machinery
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import ModuleType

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


class UpdatedUnderItError(ImportError):
    """A framework module refused because the checkout changed since the process started."""


class _Guard(importlib.abc.MetaPathFinder):
    """Refuse loading framework code that is new to this process once its checkout changed."""

    def __init__(self, stamp: Stamp, fix: str) -> None:
        self.stamp, self.fix = stamp, fix
        self.areas = tuple(str((stamp.code / "core" / area).resolve()) + "/" for area in AREAS)

    def find_spec(
        self, fullname: str, path: Sequence[str] | None, _target: ModuleType | None = None
    ) -> ModuleSpec | None:
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        origin = spec.origin if spec is not None else None
        if not origin or not str(Path(origin).resolve()).startswith(self.areas) or not self.stamp.moved():
            return None  # not framework code, or nothing changed: the usual finders load it
        raise UpdatedUnderItError(
            f"The cos framework was updated under this hub, so it won't load {fullname} (new to it) next "
            f"to its older code. What needs it is refused; what it had loaded still works. To fix: {self.fix}.",
            name=fullname,
        )


def guard(stamp: Stamp, fix: str) -> None:
    """Install the guard for this process, in place of an earlier one."""
    sys.meta_path[:] = [f for f in sys.meta_path if not isinstance(f, _Guard)]
    sys.meta_path.insert(0, _Guard(stamp, fix))
