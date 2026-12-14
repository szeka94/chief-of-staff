"""Catch a home up with the automatic steps shipped in this framework."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from importlib import import_module
from pathlib import Path
from subprocess import TimeoutExpired
from typing import TextIO, cast

from release import migrations, version

NAME = "migrate"
HELP = "apply automatic release migrations to this home"


def arguments(parser: ArgumentParser) -> None:
    """Add preview, target version and explicit home options."""
    parser.add_argument("--dry-run", action="store_true", help="list automatic steps without applying them")
    parser.add_argument("--to", help="stop at this version (default: the framework version)")
    parser.add_argument("--home", type=Path, help="migrate this home")


def _target(current: str, target: str | None, stamp: version.Stamp | None) -> str:
    selected = current if target is None else target
    if version.parse(selected) > version.parse(current):
        raise ValueError(f"target {selected} is newer than the framework ({current})")
    if stamp is not None and version.parse(selected) < version.parse(stamp.version):
        raise ValueError(f"target {selected} is older than the home's stamp ({stamp.version})")
    return selected


def _today() -> str:
    return cast(str, import_module("asks").today())


def _stamp(home: Path, target: str, old: version.Stamp | None, day: str) -> None:
    previous = old.version if old else ""
    installed = old.installed if old else day
    layout = old.layout if old else 1
    version.write_stamp(home, version.Stamp(target, previous, installed, day, layout))


def run(args: Namespace, root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Preview or run migrations; advance the stamp only after success."""
    if not home.is_dir():
        err.write(f"cos migrate: home is not a directory: {home}\n")
        return 1
    try:
        old = version.read_stamp(home)
        target = _target(version.current(root), args.to, old)
        steps = list(migrations.load(root))
        if args.dry_run:
            auto = (step for step in steps if step.kind == "auto")
            waiting = migrations.pending(home, target, steps=auto, env=None)
            out.writelines(f"Pending: {step.version} {step.id}\n" for step in waiting)
            return 0
        report = migrations.run(home, target, steps=steps, env=None)
        out.writelines(f"Applied: {ident}\n" for ident in report.applied)
        if report.failed is not None:
            err.write(f"cos migrate: {report.failed}: {report.error}\n")
            return 1
        if old is None or old.version != target:
            _stamp(home, target, old, _today())
    except (OSError, ValueError, TimeoutExpired) as exc:
        err.write(f"cos migrate: {exc}\n")
        return 1
    return 0
