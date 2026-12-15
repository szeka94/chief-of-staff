"""Run the framework's scripted feed source against this demo home."""

from __future__ import annotations

import os
from pathlib import Path
from runpy import run_path

if __name__ == "__main__":
    run_path(str(Path(os.environ["COS_ROOT"]) / "core/demo/feed_source.py"), run_name="__main__")
