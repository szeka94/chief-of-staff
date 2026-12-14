"""Check that a stamp interface supplies some text."""

from __future__ import annotations

import os
from pathlib import Path


def read_stamp(interface: Path) -> str:
    """Read the stamp text or explain which interface file needs filling in."""
    text = (interface / "docs" / "stamp.txt").read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError("docs/stamp.txt: provide the text to use as the stamp")
    return text


def main() -> None:
    """Validate the stamp supplied by the check runner."""
    read_stamp(Path(os.environ["COS_INTERFACE"]))


if __name__ == "__main__":
    main()
