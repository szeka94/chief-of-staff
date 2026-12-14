"""A local JSONL feed shared by the demo's orders, mail and notice sources."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main() -> None:
    """Print newly released records for this source and checkpoint their positions."""
    request = json.load(sys.stdin)
    config = request["config"]
    feed = Path(config["manager_home"]).parent / "feed"
    released = set(json.loads((feed / "cursor.json").read_text(encoding="utf-8"))["released"])
    sent = set(request["bookmark"] or [])
    for index, line in enumerate((feed / "events.jsonl").read_text(encoding="utf-8").splitlines()):
        if index not in released or index in sent:
            continue
        row = json.loads(line)
        if row.pop("source") == config["name"]:
            sys.stdout.write(json.dumps(row) + "\n")
            sent.add(index)
    sys.stdout.write(json.dumps({"bookmark": sorted(sent)}) + "\n")


if __name__ == "__main__":
    main()
