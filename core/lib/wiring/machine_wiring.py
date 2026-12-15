"""Order the machine wiring so external entry points all go through the install."""

from __future__ import annotations

from pathlib import Path

from wiring.items import File, Item, Link
from wiring.machine_files import archive_items, launcher_items
from wiring.panel import Panel
from wiring.prefix import Prefix


def _same_file(path: Path, target: Path) -> bool:
    return path.exists() and target.exists() and path.resolve() == target.resolve()


def _moved_home(link: Path, target: Path) -> bool:
    old = link.readlink()
    return old.is_absolute() and not link.exists() and old.parts[-3:] == target.parts[-3:]


def home_pointer(home: Path, prefix: Prefix) -> File:
    """Point package commands at the selected default home."""
    return File("home pointer", prefix.config / "home", f"{home}\n")


def machine_items(root: Path, home: Path, prefix: Prefix, python: Path) -> list[Item]:
    """Build the machine items, skipping Herdr if its home has not been created."""
    items: list[Item] = [
        home_pointer(home, prefix),
        Link("PATH manager", prefix.bin / "manager", home / "bin/manager", _same_file, _moved_home),
    ]
    if prefix.herdr.is_dir():
        items.append(Panel(home, prefix.herdr))
    return [*items, *archive_items(root, home, prefix, python), *launcher_items(root, home, prefix)]
