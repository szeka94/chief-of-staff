"""Check the statement fact against the demo's local books."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> None:
    """Return a branch answer without reading text or changing the books."""
    request = json.load(sys.stdin)
    books = Path(__file__).parents[3] / "feed/books.json"
    found = json.loads(books.read_text(encoding="utf-8")).get(request["facts"].get("statement"))
    sys.stdout.write(json.dumps({"answer": "yes" if found else "no"}) + "\n")


if __name__ == "__main__":
    main()
