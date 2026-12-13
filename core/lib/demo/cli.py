"""Run the demo in its own window, or play the tour without Herdr."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from shutil import rmtree
from subprocess import CalledProcessError, SubprocessError
from typing import IO

from .manifest import load_manifest, record_made, remove_outside, reserve_outside, write_json
from .model import MachineContext, Manifest
from .preflight import ResolvedDemo, check_target, resolve_dir, scrubbed_env
from .seed import SeedPaths, init_shop, materialize
from .tour import run_headless
from .window import down, outside_paths, reset, up, window_status
from .window_proc import Window, WindowDeps
from .window_tour import cue_one, run_window_tour


@dataclass(frozen=True)
class CliDeps:
    """Machine inputs and streams for the demo commands."""

    ctx: MachineContext
    out: IO[str]
    err: IO[str]
    window: WindowDeps | None = None


def build_parser() -> argparse.ArgumentParser:
    """Accept the destination on either side of the subcommand."""
    parser = argparse.ArgumentParser(prog="demo", description=__doc__)
    parser.add_argument("--dir", help="demo folder (outside the user home)")
    parser.add_argument("--headless", action="store_true", help="play the tour without Herdr")
    commands = parser.add_subparsers(dest="command")
    for command, help_text in (
        ("init", "build the demo home"),
        ("status", "show the demo place"),
        ("rm", "remove the demo home"),
        ("up", "open the scripted demo window"),
        ("down", "stop the demo window and core"),
        ("reset", "rewind the demo"),
        ("cue", "play one demo beat"),
        ("tour", "play the demo tour"),
    ):
        sub = commands.add_parser(command, help=help_text)
        sub.add_argument("--dir", default=argparse.SUPPRESS, help="demo folder (outside the user home)")
        if command == "cue":
            sub.add_argument("beat", metavar="beat|next")
        if command == "tour":
            sub.add_argument("--auto", action="store_true", help="play all remaining beats without pauses")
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


def _remove(resolved: ResolvedDemo, deps: CliDeps) -> None:
    directory = resolved.marker.directory
    if not directory.exists():
        return
    if not resolved.owned:
        raise ValueError(f"cannot remove folder without a demo marker: {directory}")
    allowed = {"hub": resolved.place.hub_dir}
    if deps.window is not None:
        down(resolved, deps.window)
        allowed = outside_paths(Window(resolved, deps.window))
    elif (directory / "window.json").exists() or (directory / "window.json").is_symlink():
        raise ValueError("removing a leased demo needs the window runner")
    remove_outside(load_manifest(directory), allowed)
    rmtree(directory)


def _window_command(args: argparse.Namespace, resolved: ResolvedDemo, deps: CliDeps) -> int:
    window = deps.window
    if window is None:
        raise ValueError("the demo window runner is unavailable")
    if args.command in (None, "up"):
        _init(resolved, deps)
        return up(check_target(resolved.marker.directory, deps.ctx, must_exist=True), window)
    if args.command == "cue":
        return cue_one(resolved, args.beat, window)
    if args.command == "tour":
        return run_window_tour(resolved, window, auto=args.auto)
    if args.command == "reset":
        return reset(resolved, window)
    return down(resolved, window)


def _dispatch(args: argparse.Namespace, resolved: ResolvedDemo, deps: CliDeps) -> int:
    if args.command == "init":
        _init(resolved, deps)
        deps.out.write(f"Demo home: {resolved.place.home}\n")
    elif args.command == "status":
        _status(resolved, deps)
        if deps.window is not None:
            window_status(resolved, deps.window)
    elif args.command == "rm":
        _remove(resolved, deps)
    else:
        return _window_command(args, resolved, deps)
    return 0


def run_cli(argv: Sequence[str], deps: CliDeps) -> int:
    """Check and run the requested operation, reporting refusals on stderr."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.headless and args.command:
        parser.error("choose --headless or one demo subcommand")
    try:
        directory = resolve_dir(args.dir, deps.ctx)
        if args.headless:
            return 0 if run_headless(directory, deps.ctx, deps.out).ok else 1
        needed = args.command in {"status", "down", "reset", "cue", "tour"}
        return _dispatch(args, check_target(directory, deps.ctx, must_exist=needed), deps)
    except CalledProcessError as exc:
        deps.err.write(f"demo: could not initialize the shop repository: {exc.stderr.strip()}\n")
        return 1
    except (OSError, RuntimeError, SubprocessError, TypeError, ValueError) as exc:
        deps.err.write(f"demo: {exc}\n")
        return 1
