#!/usr/bin/env python3
"""Compare a Codex worker with a Claude worker of one initiative: codex-check.py <manager home> <initiative>."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import codex_check

if __name__ == "__main__":
    sys.exit(codex_check.main(*sys.argv[1:], clock=time.monotonic, now=time.time))
