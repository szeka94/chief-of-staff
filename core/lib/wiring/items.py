"""Check and write one wiring destination without taking over foreign entries."""

from __future__ import annotations

import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class Item(Protocol):
    """One independently checkable piece of wiring."""

    @property
    def name(self) -> str:
        """The label printed next to a result."""

    def check(self) -> str | None:
        """Return a problem, or None if the item is right."""

    def apply(self) -> str:
        """Make the item right and describe the result."""


def safe_parent(path: Path) -> None:
    """Reject a destination reached through a symlink or non-directory parent."""
    for parent in reversed(path.parents):
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise NotADirectoryError(f"{parent} is not a plain directory; left it alone")


@dataclass(frozen=True)
class Link:
    """A symlink, with narrowly scoped rules for accepting or repairing old ones."""

    name: str
    path: Path
    target: Path
    equivalent: Callable[[Path, Path], bool] | None = None
    repair: Callable[[Path, Path], bool] | None = None

    def check(self) -> str | None:
        """Verify the one-hop target; some expected links intentionally dangle."""
        safe_parent(self.path)
        if self.path.is_symlink():
            if self.path.readlink() == self.target or (self.equivalent and self.equivalent(self.path, self.target)):
                return None
            return f"{self.path} points to {self.path.readlink()}, expected {self.target}"
        if self.path.exists():
            return f"{self.path} is not a symlink"
        return f"{self.path} is missing"

    def apply(self) -> str:
        """Create the link or repoint an old link recognized as ours."""
        problem = self.check()
        if problem is None:
            return "already wired"
        if self.path.is_symlink() and self.repair and self.repair(self.path, self.target):
            self.path.unlink()
        elif self.path.is_symlink() or self.path.exists():
            raise FileExistsError(f"{problem}; left it alone")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.symlink_to(self.target)
        return f"linked {self.path} -> {self.target}"


@dataclass(frozen=True)
class File:
    """A generated file whose expected contents prove ownership."""

    name: str
    path: Path
    text: str
    executable: bool = False

    def check(self) -> str | None:
        """Check contents and, for programs, the owner's execute bit."""
        safe_parent(self.path)
        try:
            mode = self.path.lstat().st_mode
        except FileNotFoundError:
            return f"{self.path} is missing"
        if not stat.S_ISREG(mode) or self.path.read_bytes() != self.text.encode("utf-8"):
            return f"{self.path} has different contents or is not a regular file"
        if self.executable and not mode & stat.S_IXUSR:
            return f"{self.path} is not executable"
        return None

    def apply(self) -> str:
        """Create the file, or fix the mode of a matching program."""
        problem = self.check()
        if problem is None:
            return "already wired"
        if self.executable and self.path.is_file() and not self.path.is_symlink():
            info = self.path.stat()
            if info.st_nlink == 1 and self.path.read_bytes() == self.text.encode("utf-8"):
                self.path.chmod(info.st_mode | stat.S_IXUSR)
                return f"made {self.path} executable"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            stream = self.path.open("x", encoding="utf-8")
        except FileExistsError as exc:
            raise FileExistsError(f"{problem}; left it alone") from exc
        with stream:
            stream.write(self.text)
        if self.executable:
            self.path.chmod(0o755)
        return f"wrote {self.path}"
