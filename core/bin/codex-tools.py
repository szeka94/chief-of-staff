#!/usr/bin/env python3
"""The tool server a Codex worker talks to instead of the real one: codex-tools.py <its Codex home> <server>."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import codex_proxy

if __name__ == "__main__":
    codex_proxy.serve(
        codex_proxy.read(Path(sys.argv[1]), sys.argv[2]), os.environ, time.monotonic, sys.stdin, sys.stdout
    )
