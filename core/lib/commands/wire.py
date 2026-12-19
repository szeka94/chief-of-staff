"""Check or rebuild the selected install's wiring without activating units."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TextIO

import paths
import place
from wiring import layout
from wiring.install_links import install_items
from wiring.items import Item
from wiring.machine_files import activation
from wiring.machine_wiring import machine_items
from wiring.prefix import Prefix

NAME = "wire"
HELP = "check or rebuild the install's links and machine files"


def arguments(parser: ArgumentParser) -> None:
    """Add the home, prefix and wiring modes."""
    parser.add_argument("--check", action="store_true", help="report broken wiring without writing anything")
    parser.add_argument("--prefix", type=Path, help="put machine files under this folder")
    parser.add_argument("--in-install-only", action="store_true", help="do not touch machine files")
    parser.add_argument("--home", type=Path, help="wire this home")


def _plan(args: Namespace, root: Path, home: Path) -> tuple[list[Item], tuple[str, ...]]:
    if any(char in str(home) for char in "\r\n\0"):
        raise ValueError("the home must fit on one line")
    items = install_items(root, home)
    layout.require_split(home)
    if args.in_install_only:
        return items, ()
    env, user, system, python = paths.machine()
    if args.prefix is not None:
        prefix = Prefix.under(paths.absolute(args.prefix), system)
    else:
        location = place.load(home, env=env, user_home=user)
        if not location.primary:
            raise ValueError("a keyed home needs --in-install-only or its own --prefix")
        prefix = Prefix.real({**env, "HERDR_APP_HOME": str(location.herdr_home)}, user, system)
    return [*items, *machine_items(root, home, prefix, python)], activation(prefix)


def _visit(item: Item, *, check: bool, out: TextIO, err: TextIO) -> bool:
    try:
        if check:
            report = item.check()
            if report is not None:
                err.write(f"{item.name}: {report}\n")
                return False
        else:
            out.write(f"{item.name}: {item.apply()}\n")
    except (OSError, ValueError) as exc:
        err.write(f"{item.name}: {exc}\n")
        return False
    return True


def run(args: Namespace, root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Run the wiring plan in order, reporting each broken item in check mode."""
    try:
        items, commands = _plan(args, root, paths.absolute(home))
    except (OSError, ValueError) as exc:
        err.write(f"cos wire: {exc}\n")
        return 1
    failed = False
    for item in items:
        if not _visit(item, check=args.check, out=out, err=err):
            if not args.check:
                return 1
            failed = True
    if args.check:
        return int(failed)
    if commands:
        if args.prefix is not None:
            out.write("Units are staged under --prefix. Run these commands only where those units are visible.\n")
        out.write("To load the archive units, run:\n")
        out.writelines(f"  {command}\n" for command in commands)
    return 0
