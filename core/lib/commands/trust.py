"""Record Claude Code's trust in every initiative manager's home, so none stops at its question.

An initiative manager starts with its home passed as `--add-dir`. Claude Code asks before it adds a
folder it has no trust record for ("Adding a new directory: … trust?"), and a home that holds a
`.git` of its own is not covered by the trust of the folder above it. Nobody watches a tab a fleet
start opens: it waits at the question, or answers "No". `cos run` and `cos restart` record the trust
before each start (claude_home.py); this command does it for every home at once, for an install, a
switch and the release migration.
"""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TextIO

import claude_home
import instance
import paths

NAME = "trust"
HELP = "record Claude Code's trust in every initiative manager's home (--check: only say which lack it)"


def arguments(parser: ArgumentParser) -> None:
    """Add the check-only and explicit home options."""
    parser.add_argument("--check", action="store_true", help="change nothing; exit 1 when a home lacks it")
    parser.add_argument("--home", type=Path, help="the manager's home (default: this one)")


def homes(home: Path) -> list[Path]:
    """The homes passed with --add-dir: an initiative manager's, with its own settings."""
    return [
        folder
        for folder in instance.initiative_managers(home).values()
        if (folder / ".claude" / "settings.json").is_file()
    ]


def run(args: Namespace, _root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Trust the homes that lack it, or with --check say which do."""
    env = paths.machine()[0]
    try:
        wanted = homes(Path(args.home or home).resolve())
        missing = claude_home.untrusted(wanted, env)
        if args.check:
            out.writelines(f"untrusted: {folder}\n" for folder in missing)
            return 1 if missing else 0
        out.writelines(f"trusted: {folder}\n" for folder in claude_home.trust(missing, env))
    except (OSError, ValueError) as exc:
        err.write(f"cos trust: {exc}\n")
        return 1
    return 0
