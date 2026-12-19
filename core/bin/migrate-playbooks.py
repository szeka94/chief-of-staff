"""Move a home's private skill rules without overwriting existing work."""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path


def _plan(home: Path) -> tuple[list[tuple[Path, Path]], list[Path]]:
    """Preflight every destination. A retry can finish an interrupted link and unlink."""
    moves = []
    folders = []
    for scope in [home, *sorted((home / "initiatives").glob("*"))]:
        old = scope / "overrides"
        if not old.exists():
            continue
        if scope.is_symlink() or old.is_symlink() or old.resolve() != old.absolute():
            raise ValueError(f"linked rules directory: {old}")
        folders.append(old)
        for source in sorted(old.iterdir()):
            if source.is_symlink() or not source.is_file() or not re.fullmatch(r"[\w-]+\.md", source.name, re.ASCII):
                raise ValueError(f"relocate custom files first: {source}")
            target = scope / "skills" / "extend" / source.stem / "SKILL.md"
            if source.name == "initiative-manager.md" and scope != home:
                target = scope / "playbook.md"
            if target.resolve() != target.absolute() or (target.exists() and not target.samefile(source)):
                raise ValueError(f"resolve conflicting destination: {target}")
            moves.append((source, target))
    return moves, folders


def migrate(home: Path, *, check: bool) -> bool:
    """Move only preflighted rules, keeping custom files intact."""
    moves, folders = _plan(home)
    if check:
        return not folders
    for source, target in moves:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, target)
        except FileExistsError:
            if target.is_symlink() or not target.samefile(source):
                raise
        source.unlink()
    for folder in folders:
        folder.rmdir()
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        raise SystemExit(0 if migrate(Path.cwd(), check=args.check) else 1)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
