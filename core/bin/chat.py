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

import paths
from chat import fail
from chat.commands import _discovery


def main(argv: list[str] | None = None) -> int:
    """Resolve the home, then run the command named on the line."""
    ap = argparse.ArgumentParser(prog="chat.py", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--home", type=Path, help="the manager home (default: $MANAGER_HOME, else the one this file is in)")
    sub = ap.add_subparsers(dest="command", required=True)
    _discovery.register(import_module, sub.add_parser)
    args = ap.parse_args(argv)
    try:
        home = paths.home(explicit=args.home, called=__file__)
        status: int = args.chat_command(args, home)
    except (OSError, ValueError, paths.NoHomeError) as exc:
        return fail(args, str(exc))
    return status


if __name__ == "__main__":
    sys.exit(main())
