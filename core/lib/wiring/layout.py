"""Recognize old portfolios without mistaking a checkout or an initiative for one."""

from __future__ import annotations

from pathlib import Path

from release import version

SPLIT = 2
MIGRATION = "migrate-install"
INSTALL = "Run core/bin/cos.py install --home ~/manager from a separate framework checkout."


def detect(home: Path) -> str:
    """Inspect only the portfolio. A damaged split install needs repair, never conversion."""
    stamp = version.read_stamp(home)
    if stamp is not None:
        return "split" if stamp.layout == SPLIT else "legacy"
    core = home / "core"
    if (home / ".cos/root").is_symlink():
        raise ValueError(f"{home}: missing split version stamp. Restore .cos/version.toml from backup.")
    if (
        not core.is_symlink()
        and core.is_dir()
        and any((home / name).is_file() for name in (".claude/settings.json", "mission.md", "manager.toml"))
    ):
        return "legacy"
    return "uninstalled"


def require_split(home: Path) -> version.Stamp:
    """Keep repair and release operations out of combined installations."""
    stamp = version.read_stamp(home)
    if stamp is None or stamp.layout != SPLIT:
        raise ValueError(f"{home} is not a split install. For an existing manager follow /{MIGRATION}. {INSTALL}")
    return stamp


def separate(root: Path, home: Path) -> None:
    """Private records and framework files must have disjoint directory trees."""
    code, target = root.resolve(), home.resolve()
    if detect(root) == "legacy":
        raise ValueError(f"the framework contains private data. Follow /{MIGRATION} from a clean checkout.")
    if code == target or code in target.parents or target in code.parents:
        raise ValueError("install needs a home apart from the framework")


def check(home: Path, root: Path) -> str:
    """Check that the launcher and the active links agree on a single framework."""
    kind = detect(home)
    if kind == "split" and (
        not (home / ".cos/root").is_symlink()
        or (home / ".cos/root").resolve() != root.resolve()
        or not (home / "core").is_symlink()
        or (home / "core").resolve() != root / "core"
    ):
        raise ValueError(f"check the framework link with cos wire --home {home} --in-install-only --check")
    return kind
