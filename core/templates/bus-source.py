"""Copy to sources/<name>.py with its sidecar, then approve the pair.

A source reads one JSON line with bookmark, config and now. Write one JSON object
per new event (kind, text, optional key, level, action and flat facts). Give the same
real event the same key. Write diagnostics to stderr and exit nonzero on failure.
Never put secrets in events or in the bookmark. Finish with the updated bookmark.
"""

from __future__ import annotations

import json
import sys


def main() -> int:
    """Read the request and preserve its bookmark until a poll is implemented."""
    request = json.loads(sys.stdin.readline())
    # Add a read-only poll here. Print only new events, then update the bookmark.
    sys.stdout.write(json.dumps({"bookmark": request["bookmark"]}, allow_nan=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
