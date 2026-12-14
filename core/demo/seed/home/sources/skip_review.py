"""Emit one local review notice per scheduled poll."""

from __future__ import annotations

import json
import sys


def main() -> None:
    """Print the review notice for this source."""
    request = json.load(sys.stdin)
    name = request["config"]["name"]
    sys.stdout.write(json.dumps({"kind": "scheduled_review", "text": f"Review from {name}", "level": "info"}) + "\n")


if __name__ == "__main__":
    main()
