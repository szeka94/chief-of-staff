"""Persist demo ownership and verify outside paths before deleting them."""

from __future__ import annotations

import json
import stat
from collections.abc import Mapping
from pathlib import Path
from shutil import rmtree
from tempfile import TemporaryDirectory
from typing import cast

from .model import Manifest, Marker, OutsideEntry, parse_marker


def write_json(path: Path, data: Mapping[str, object]) -> None:
    """Replace one record atomically, leaving no temporary file behind."""
    with TemporaryDirectory(dir=path.parent) as folder:
        temporary = Path(folder) / path.name
        temporary.write_text(json.dumps(dict(data)) + "\n", encoding="utf-8")
        temporary.replace(path)


def read_record(path: Path) -> dict[str, object]:
    """Read a local JSON object without following a symlink at the record."""
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"{path}: expected a regular file")
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"{path}: expected a JSON object")
    return cast(dict[str, object], data)


def read_marker(demo_dir: Path) -> Marker | None:
    """Read a local marker, returning None only when it is absent."""
    try:
        return parse_marker(read_record(demo_dir / ".cos-demo"))
    except FileNotFoundError:
        return None


def _entry(item: object) -> OutsideEntry:
    if not isinstance(item, dict):
        raise TypeError("invalid outside path record")
    kind, path, state = (item.get(name) for name in ("kind", "path", "state"))
    if not isinstance(kind, str) or not isinstance(path, str) or not Path(path).is_absolute():
        raise ValueError("invalid outside path or kind")
    if state == "reserved" and "dev" not in item and "ino" not in item:
        return OutsideEntry(kind, Path(path))
    dev, ino = item.get("dev"), item.get("ino")
    if state != "made" or type(dev) is not int or type(ino) is not int or dev < 0 or ino <= 0:
        raise ValueError("invalid outside path state or identity")
    return OutsideEntry(kind, Path(path), dev, ino)


def load_manifest(demo_dir: Path) -> Manifest:
    """Read a journal only when it belongs to this demo folder."""
    data = read_record(demo_dir / "manifest.json")
    marker = parse_marker(data)
    outside = data.get("outside")
    if marker.directory != demo_dir or not isinstance(outside, list):
        raise ValueError("manifest does not describe this demo folder")
    entries = tuple(_entry(item) for item in outside)
    if len({entry.path for entry in entries}) != len(entries):
        raise ValueError("duplicate outside path in manifest")
    return Manifest(marker, entries)


def reserve_outside(demo_dir: Path, kind: str, target: Path) -> None:
    """Record an absent outside path before creating it."""
    manifest = load_manifest(demo_dir)
    if not target.is_absolute() or target.is_relative_to(demo_dir):
        raise ValueError(f"not an outside path: {target}")
    if target.exists() or target.is_symlink() or any(entry.path == target for entry in manifest.outside):
        raise ValueError(f"outside path already exists or is reserved: {target}")
    journal = Manifest(manifest.marker, (*manifest.outside, OutsideEntry(kind, target)))
    write_json(demo_dir / "manifest.json", journal.data())


def record_made(demo_dir: Path, kind: str, target: Path) -> None:
    """Identify a newly created, previously reserved path by device and inode."""
    manifest = load_manifest(demo_dir)
    reserved = OutsideEntry(kind, target)
    if reserved not in manifest.outside:
        raise ValueError(f"outside path was not reserved: {target}")
    info = target.lstat()
    if stat.S_ISLNK(info.st_mode) or target.resolve() != target:
        raise ValueError(f"outside path must not follow a link: {target}")
    entry = OutsideEntry(kind, target, info.st_dev, info.st_ino)
    entries = tuple(entry if old == reserved else old for old in manifest.outside)
    write_json(demo_dir / "manifest.json", Manifest(manifest.marker, entries).data())


def _verify(entry: OutsideEntry, allowed: Mapping[str, Path]) -> bool:
    path = entry.path
    if allowed.get(entry.kind) != path or path.resolve() != path:
        raise ValueError(f"outside path does not belong to this demo place: {path}")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode) or (info.st_dev, info.st_ino) != (entry.dev, entry.ino):
        raise ValueError(f"outside path ownership could not be verified: {path}")
    return True


def remove_outside(manifest: Manifest, allowed: Mapping[str, Path]) -> list[Path]:
    """Verify all entries before deleting any that still exist."""
    owned = [entry.path for entry in manifest.outside if _verify(entry, allowed)]
    for path in owned:
        if path.is_dir():
            rmtree(path)
        else:
            path.unlink()
    return owned


def forget_absent(demo_dir: Path, kind: str, target: Path) -> None:
    """Release a journal slot after its path has gone, so it can be reserved again."""
    if target.exists() or target.is_symlink():
        raise ValueError(f"outside path still exists: {target}")
    manifest = load_manifest(demo_dir)
    entries = tuple(entry for entry in manifest.outside if (entry.kind, entry.path) != (kind, target))
    if entries != manifest.outside:
        write_json(demo_dir / "manifest.json", Manifest(manifest.marker, entries).data())


def verify_outside(manifest: Manifest, allowed: Mapping[str, Path]) -> set[Path]:
    """Return existing, verified outside paths without removing any."""
    return {entry.path for entry in manifest.outside if _verify(entry, allowed)}
