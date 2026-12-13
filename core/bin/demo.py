#!/usr/bin/env python3
"""Operate on a separate chief-of-staff demo home."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from demo.cli import CliDeps, run_cli
from demo.model import MachineContext


def main(argv: Sequence[str] | None = None) -> int:
    """Pass the caller's machine view to the demo commands."""
    ctx = MachineContext(dict(os.environ), Path.home(), Path.cwd(), os.getuid(), paths.ROOT)
    return run_cli(sys.argv[1:] if argv is None else argv, CliDeps(ctx, sys.stdout, sys.stderr))


if __name__ == "__main__":
    sys.exit(main())
