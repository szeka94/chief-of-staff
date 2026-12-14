"""Reuse the existing Attention mod wiring when a Herdr home is present."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import cast

from wiring.items import File, safe_parent


@dataclass(frozen=True)
class Panel:
    """An optional Herdr mod, delegated to Attention's existing helpers."""

    home: Path
    herdr: Path
    name = "Herdr mod"

    def _pointer(self) -> File:
        return File(self.name, self.herdr / "cos-home", f"{self.home}\n")

    def check(self) -> str | None:
        """Check the mod link and its pointer without reloading the mod."""
        safe_parent(self.herdr / "mods/attention")
        pointer = self._pointer().check()
        if pointer is not None:
            return pointer
        link = import_module("attention").mod_link(self.home, self.herdr)
        return None if link["ours"] else f"{link['link']} does not point to this home's Attention mod"

    def apply(self) -> str:
        """Call the existing installer only for this home's link and pointer."""
        problem = self.check()
        if problem is None:
            return "already wired"
        pointer = self._pointer().path
        if pointer.is_symlink() or (pointer.exists() and self._pointer().check() is not None):
            raise FileExistsError(problem)
        attention = import_module("attention")
        target = self.herdr / "mods/attention"
        link = attention.mod_link(self.home, self.herdr)
        if target.is_symlink() and Path(link["target"]) != self.home / attention.MOD_FOLDER:
            raise FileExistsError(f"{target} points to {link['target']}; left it alone")
        try:
            return cast(str, attention.install_mod(self.home, target))
        except SystemExit as exc:
            raise ValueError(str(exc)) from exc
