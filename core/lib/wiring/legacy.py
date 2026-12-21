"""Copy private records from an offline combined manager into a new split home."""

from __future__ import annotations

import shutil
from pathlib import Path

from release import version
from wiring import layout
from wiring.items import safe_parent

# Only these trees are owner records. Leave the old Git history and any local
# framework changes in the backup for review. Never traverse project links.
_RECORDS = {
    "mission.md",
    "state.md",
    "journal.md",
    "TODO.md",
    "IDEAS.md",
    "playbook.md",
    "manager.toml",
    "owner.toml",
    "initiatives",
    "projects",
    "reports",
    "archive",
    "briefings",
    "briefs",
    "sources",
    "dispatchers",
    "hub-tools",
    "asks",
    "attention",
    "inbox",
    "outbox",
    "overrides",
    "skills",
    "launchers",
    "policies",
    "store",
    "owner",
    ".signals",
    "signals",
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".cos/migrations.log",
}


def plan(root: Path, source: Path) -> tuple[list[Path], list[str]]:
    """Check all roots and return relative paths to copy and names needing review."""
    safe_parent(source / "mission.md")
    layout.separate(root, source)
    if layout.detect(source) != "legacy":
        raise ValueError("expected a combined manager backup")
    stamp = version.read_stamp(source)
    if stamp and version.parse(stamp.version) > version.parse(version.current(root)):
        raise ValueError("the backup is newer than the framework. Update the checkout before importing.")
    for name in ("mission.md", ".claude/settings.json"):
        path = source / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"expected a regular file at {path}")
    copy, review = [], []
    for folder in ("", "bin", ".claude", ".claude/skills", ".claude/agents", ".cos"):
        parent = source / folder
        safe_parent(parent / "entry")
        if not parent.is_dir():
            continue
        for path in sorted(parent.iterdir()):
            rel = path.relative_to(source)
            if (
                str(rel) in _RECORDS
                or (folder == "bin" and path.name not in {"manager", "demo", "cos", "__pycache__"})
                or (folder == ".claude/skills" and not (root / rel).exists())
                or (folder == ".claude/agents" and path.name != "manager.md")
            ):
                copy.append(rel)
            elif str(rel) not in {"bin", ".claude", ".claude/skills", ".claude/agents", ".cos"}:
                review.append(str(rel))
    return copy, review


def preflight(root: Path, source: Path, home: Path) -> tuple[list[Path], list[str]]:
    """Only import into a new destination outside the backup."""
    if source == home or source in home.parents or home in source.parents:
        raise ValueError("the backup and the new home must be separate folders")
    if home.exists() or home.is_symlink():
        raise ValueError("restore requires a new home path. Keep the existing folder intact.")
    return plan(root, source)


def restore(source: Path, home: Path, records: list[Path]) -> None:
    """The caller supplies a new, empty destination. Preserve even dangling links."""
    for rel in records:
        src, dest = source / rel, home / rel
        safe_parent(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            dest.symlink_to(src.readlink())
        elif src.is_dir():
            shutil.copytree(src, dest, symlinks=True)
        else:
            with src.open("rb") as old, dest.open("xb") as new:
                shutil.copyfileobj(old, new)
            shutil.copystat(src, dest)
