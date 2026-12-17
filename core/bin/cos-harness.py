#!/usr/bin/env python3
"""Put the pi stand-in on this tab's PATH, then exec its unchanged launcher."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--harness", choices=("pi",), required=True)
    ap.add_argument("--role", choices=("initiative-manager", "agent", "ticket-agent", "specialist"), required=True)
    ap.add_argument("--initiative", required=True)
    ap.add_argument("command", nargs=argparse.REMAINDER)
    args = ap.parse_args(argv)
    if len(args.command) < 2 or args.command[0] != "--":
        ap.error("give the launcher and its arguments after --")
    core = Path(__file__).resolve().parents[1]
    env = dict(os.environ, COS_HARNESS=args.harness, COS_ROLE=args.role,
               COS_INITIATIVE=args.initiative, COS_START_FOLDER=str(Path.cwd()))
    env["PATH"] = os.pathsep.join([str(core / "harness" / "pi" / "bin"), *os.get_exec_path(env)])
    try:
        os.execvpe(args.command[1], args.command[1:], env)
    except OSError as exc:
        print(f"cos-harness: can't start {args.command[1]}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
