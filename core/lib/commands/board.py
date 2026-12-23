"""Show the boards the initiatives write to with no prompt, and record the owner's approval of them."""

from __future__ import annotations

import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TextIO

import boards
import instance

NAME = "board"
HELP = "show each initiative's ticket board; `approve`: the owner approves them as they are now"


def arguments(parser: ArgumentParser) -> None:
    """Show by default."""
    parser.add_argument("action", nargs="?", choices=("show", "approve"), default="show")
    parser.add_argument("--home", type=Path)


def _show(home: Path, out: TextIO) -> None:
    wrong = boards.problems(home)
    found_now = boards.current(home)
    for name, found in sorted(found_now.items()):
        print(f"{name}: {', '.join(found.names) or 'no names'} · {found.project}", file=out)
        print(f"  tools: {', '.join(found.tools)} · {found.project_arg} · {found.action_arg}", file=out)
        for why in wrong.get(name, []):
            print(f"  ! {why}", file=out)
    for name in sorted(set(wrong) - set(found_now)):
        print(f"{name}: {'; '.join(wrong[name])}", file=out)
    if not boards.ever_approved(home):
        print("The owner has not approved any board yet: cos board approve", file=out)


def _refusal(home: Path) -> str:
    """Why the boards can't be approved here; empty when they can."""
    if again := boards.twice(boards.current(home)):
        return f"claimed twice: {', '.join(again)}. Correct that first."
    if not sys.stdin.isatty():
        return "approving is the owner's, in a terminal (the command-for-owner skill)"
    return ""


def _approve(home: Path, out: TextIO, err: TextIO) -> int:
    if why := _refusal(home):
        print(f"cos board: {why}", file=err)
        return 1
    print("Agents write to these boards with no prompt. Enter approves, Ctrl+C leaves it.", file=out, flush=True)
    if approved := bool(sys.stdin.readline()):
        boards.approve(home)
    print("Approved." if approved else "Left as it was.", file=out)
    return 0


def run(args: Namespace, _root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """List the boards; to approve them, wait for Enter in a terminal."""
    try:
        home = instance.load(home).parent or home
        _show(home, out)
        return _approve(home, out, err) if args.action == "approve" else 0
    except KeyboardInterrupt:
        return 1
    except (OSError, ValueError, TypeError) as exc:
        print(f"cos board: {exc}", file=err)
        return 1
