"""Scaffold a home apart from the framework, then offer the setup interview."""

from __future__ import annotations

import os
from argparse import ArgumentParser, Namespace
from collections.abc import Callable, Mapping
from importlib import import_module
from pathlib import Path
from typing import TextIO, cast

import paths
from wiring.install_links import prepare_home
from wiring.machine_wiring import home_pointer
from wiring.prefix import Prefix

NAME = "install"
HELP = "make a manager home apart from the framework"


def arguments(parser: ArgumentParser) -> None:
    """Require a target home and add the scaffold and pointer options."""
    parser.add_argument("--home", type=Path, required=True, help="make the install in this folder")
    parser.add_argument(
        "--from-legacy", type=Path, help="copy an offline combined backup into a new home, skipping the interview"
    )
    parser.add_argument("--default", action="store_true", help="point package commands at this home by default")
    parser.add_argument("--scaffold-only", action="store_true", help="do not start the setup interview")
    parser.add_argument("--prefix", type=Path, help="put the default pointer under this folder")


def _interview(
    home: Path, env: Mapping[str, str], exec_process: Callable[[str, list[str], dict[str, str]], None]
) -> None:
    os.chdir(home)
    exec_process("claude", ["claude", "/install"], {**env, "MANAGER_HOME": str(home)})


def _default(home: Path, under: Path | None) -> None:
    env, user, system, _ = paths.machine()
    prefix = Prefix.under(paths.absolute(under), system) if under is not None else Prefix.real(env, user, system)
    home_pointer(home, prefix).apply()


def run(args: Namespace, root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Build an install and optionally set its pointer or start the interview."""
    try:
        home = paths.absolute(home)
        backup = paths.absolute(args.from_legacy) if args.from_legacy else None
        review = prepare_home(root, home, day=cast(str, import_module("asks").today()), backup=backup)
        if backup:
            print("Backup unchanged. Review items left there before starting the manager:", file=out)
            for name in review:
                print(f"  {name}", file=out)
            print("Follow /migrate-install for verification and rollback.", file=out)
        if args.default:
            _default(home, args.prefix)
        out.write(f"Manager home: {home}\n")
        settings = home / ".claude/settings.json"
        if backup is None and not args.scaffold_only and not (settings.exists() or settings.is_symlink()):
            env, _, _, _ = paths.machine()
            out.flush()
            _interview(home, env, os.execvpe)
    except (OSError, ValueError) as exc:
        err.write(f"cos install: {exc}\n")
        return 1
    return 0
