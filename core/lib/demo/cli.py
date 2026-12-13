"""Dispatch demo home commands without starting Herdr or any agent."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from shutil import rmtree
from subprocess import CalledProcessError
from typing import IO

from .manifest import load_manifest, record_made, remove_outside, reserve_outside, write_json
from .model import MachineContext, Manifest
from .preflight import ResolvedDemo, check_target, resolve_dir, scrubbed_env
from .seed import SeedPaths, init_shop, materialize


@dataclass(frozen=True)
class CliDeps:
    """Machine inputs and streams for the demo commands."""

    ctx: MachineContext
    out: IO[str]
    err: IO[str]


def build_parser() -> argparse.ArgumentParser:
    """Accept the destination on either side of the subcommand."""
    parser = argparse.ArgumentParser(prog="demo", description=__doc__)
    parser.add_argument("--dir", help="demo folder (outside the user home)")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, help_text in (
        ("init", "build the demo home"),
        ("status", "show the demo place"),
        ("rm", "remove the demo home"),
    ):
        sub = commands.add_parser(command, help=help_text)
        sub.add_argument("--dir", default=argparse.SUPPRESS, help="demo folder (outside the user home)")
    return parser


def _init(resolved: ResolvedDemo, deps: CliDeps) -> None:
    directory = resolved.marker.directory
    if resolved.owned:
        load_manifest(directory)
        return
    hub = resolved.place.hub_dir
    if hub.exists() or hub.is_symlink():
        raise ValueError(f"demo hub path already exists: {hub}")
    directory.mkdir(mode=0o700, exist_ok=True)
    paths = SeedPaths(deps.ctx.root, directory)
    materialize(paths, resolved.marker.key)
    write_json(directory / ".cos-demo", resolved.marker.data())
    write_json(directory / "manifest.json", Manifest(resolved.marker).data())
    init_shop(paths, scrubbed_env(resolved, deps.ctx))
    if hub.parent.is_dir():
        reserve_outside(directory, "hub", hub)
        hub.mkdir(mode=0o700)
        record_made(directory, "hub", hub)


def _status(resolved: ResolvedDemo, deps: CliDeps) -> None:
    directory = resolved.marker.directory
    load_manifest(directory)
    configured = resolved.place
    deps.out.write(
        f"Demo: {directory}\nHome: {configured.home}\nKey: {configured.key}\n"
        f"Herdr session: {configured.hc_session}\nHerdr home: {configured.herdr_home}\n"
        f"Hub: {configured.hub_dir}\nManifest: {directory / 'manifest.json'}\n"
    )


def _remove(resolved: ResolvedDemo) -> None:
    directory = resolved.marker.directory
    if not directory.exists():
        return
    if not resolved.owned:
        raise ValueError(f"cannot remove folder without a demo marker: {directory}")
    remove_outside(load_manifest(directory), {"hub": resolved.place.hub_dir})
    rmtree(directory)


def run_cli(argv: Sequence[str], deps: CliDeps) -> int:
    """Check and run the requested operation, reporting refusals on stderr."""
    args = build_parser().parse_args(argv)
    try:
        directory = resolve_dir(args.dir, deps.ctx)
        resolved = check_target(directory, deps.ctx, must_exist=args.command == "status")
        if args.command == "init":
            _init(resolved, deps)
            deps.out.write(f"Demo home: {resolved.place.home}\n")
        elif args.command == "status":
            _status(resolved, deps)
        else:
            _remove(resolved)
    except CalledProcessError as exc:
        deps.err.write(f"demo: could not initialize the shop repository: {exc.stderr.strip()}\n")
        return 1
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        deps.err.write(f"demo: {exc}\n")
        return 1
    return 0
