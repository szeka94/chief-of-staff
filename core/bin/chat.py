#!/usr/bin/env python3
"""The chat window's CLI: what the Herdr chat mod (core/herdr/chat/) calls, and a way to try it.

    chat.py [--home DIR] <command> [--json] ...

The commands are the modules in core/lib/chat/commands/ (`chat.py --help` lists them). With --json
a command prints one JSON object; a failure is {"error": "..."} and exit 1. Off unless the home's
manager.toml has `[chat] enabled = true`.
"""

from __future__ import annotations

import argparse
import sys
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import instance
import paths
from chat import fail
from chat.commands import _discovery


def _manager_home(home: Path) -> Path:
    """Return the manager's home, where the chat lives.

    Run from an initiative manager, $MANAGER_HOME is the initiative's home: go to its [instance] parent.
    """
    if not (home / "manager.toml").is_file():
        return home
    inst = instance.load(home)
    return inst.parent if inst.kind == "initiative" and inst.parent else home


def main(argv: list[str] | None = None) -> int:
    """Resolve the home, then run the command named on the line."""
    ap = argparse.ArgumentParser(prog="chat.py", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--home", type=Path, help="the manager home (default: $MANAGER_HOME, else the one this file is in)")
    sub = ap.add_subparsers(dest="command", required=True)
    _discovery.register(import_module, sub.add_parser)
    args = ap.parse_args(argv)
    try:
        home = _manager_home(paths.home(explicit=args.home, called=__file__))
        status: int = args.chat_command(args, home)
    except (OSError, ValueError, paths.NoHomeError) as exc:
        return fail(args, str(exc))
    return status


if __name__ == "__main__":
    sys.exit(main())
