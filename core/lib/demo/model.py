"""Identity and on-disk records for a demo folder."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

VERSION = 1


@dataclass(frozen=True)
class MachineContext:
    """The caller's paths and environment, supplied by the entry point."""

    env: Mapping[str, str]
    user_home: Path
    cwd: Path
    uid: int
    root: Path


class Marker(NamedTuple):
    """Identity of a demo at its resolved location."""

    directory: Path
    key: str

    def data(self) -> dict[str, object]:
        """Fields shared by the marker and manifest."""
        return {"version": VERSION, "dir": str(self.directory), "key": self.key}


class OutsideEntry(NamedTuple):
    """A path reserved for creation or identified by its device and inode."""

    kind: str
    path: Path
    dev: int | None = None
    ino: int | None = None

    def data(self) -> dict[str, object]:
        """Return the journal record for this entry."""
        data = {"kind": self.kind, "path": str(self.path)}
        if self.dev is None:
            return {**data, "state": "reserved"}
        return {**data, "state": "made", "dev": self.dev, "ino": self.ino}


class Manifest(NamedTuple):
    """A demo's outside-path journal."""

    marker: Marker
    outside: tuple[OutsideEntry, ...] = ()

    def data(self) -> dict[str, object]:
        """Return the journal with its demo identity."""
        return {**self.marker.data(), "outside": [entry.data() for entry in self.outside]}


def derive_key(demo_dir: Path) -> str:
    """Derive a short place key from the already resolved demo folder."""
    return f"demo-{sha256(str(demo_dir).encode('utf-8')).hexdigest()[:6]}"


def parse_marker(raw: dict[str, object]) -> Marker:
    """Check the version, absolute path and matching place key."""
    version, directory, key = (raw.get(name) for name in ("version", "dir", "key"))
    if type(version) is not int or version != VERSION or not isinstance(directory, str):
        raise ValueError("invalid demo marker identity")
    path = Path(directory)
    if not path.is_absolute() or "\0" in directory or key != derive_key(path):
        raise ValueError("invalid demo marker path or key")
    return Marker(path, derive_key(path))
