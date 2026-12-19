"""Report the installation layout without starting a session."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TextIO

import paths
from wiring import layout, legacy

NAME = "layout"
HELP = "identify a split home, legacy manager or uninstalled checkout"


def arguments(parser: ArgumentParser) -> None:
    """Accept an explicit portfolio home."""
    parser.add_argument("--home", type=Path)
    parser.add_argument("--plan", action="store_true", help="preview the private records a legacy import would copy")


def run(args: Namespace, root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Fail closed on a malformed stamp."""
    try:
        home = paths.absolute(home)
        kind = layout.check(home, root)
        print(kind, file=out)
        if args.plan and kind == "legacy":
            records, review = legacy.plan(root, home)
            for record in records:
                print(f"Copy: {record}", file=out)
            for name in review:
                print(f"Review separately: {name}", file=out)
    except (OSError, ValueError) as exc:
        print(f"cos layout: {exc}", file=err)
        return 1
    return 0
