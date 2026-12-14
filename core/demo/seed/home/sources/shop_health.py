"""Exit unsuccessfully when the demo feed says the shop source is down."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> int:
    """Read this poll's local health input and return its exit status."""
    request = json.load(sys.stdin)
    health = Path(request["config"]["manager_home"]).parent / "feed/health.json"
    return int(json.loads(health.read_text(encoding="utf-8"))["fail"])


if __name__ == "__main__":
    sys.exit(main())
