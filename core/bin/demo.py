#!/usr/bin/env python3
"""Operate on a separate chief-of-staff demo home."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from demo.cli import CliDeps, run_cli
from demo.model import MachineContext
from demo.window_proc import WindowDeps, run_proc


def main(argv: Sequence[str] | None = None) -> int:
    """Pass the caller's machine view to the demo commands."""
    ctx = MachineContext(dict(os.environ), Path.home(), Path.cwd(), os.getuid(), paths.ROOT)
    window = WindowDeps(ctx, run_proc, time.time, time.sleep, sys.stdin, sys.stdout)
    return run_cli(sys.argv[1:] if argv is None else argv, CliDeps(ctx, sys.stdout, sys.stderr, window))


if __name__ == "__main__":
    sys.exit(main())
