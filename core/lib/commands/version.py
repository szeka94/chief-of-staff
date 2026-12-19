"""Report the framework version and the selected home's stamp without writing either."""

from __future__ import annotations

import json
from argparse import ArgumentParser, Namespace
from dataclasses import asdict
from pathlib import Path
from typing import TextIO

import paths
from release import version

NAME = "version"
HELP = "show the framework version and the install's stamp"


def arguments(parser: ArgumentParser) -> None:
    """Add the version command's output format and explicit home options."""
    parser.add_argument("--json", action="store_true", help="print a JSON record")
    parser.add_argument("--home", type=Path, help="read the stamp from this home")


def run(args: Namespace, root: Path, home: Path, out: TextIO, *, err: TextIO) -> int:
    """Print the local version record; a bad version or stamp is an error."""
    try:
        current = version.current(root)
        stamp = version.read_stamp(home)
        kind = paths.kind(root)
    except (OSError, ValueError) as exc:
        err.write(f"cos version: {exc}\n")
        return 1
    installed = stamp.version if stamp else "0.0.0"
    # Without release notes we can tell whether the home is behind, but not by how many releases.
    behind_by = None if version.parse(installed) < version.parse(current) else 0
    record = asdict(stamp) if stamp else None
    if args.json:
        out.write(
            json.dumps(
                {
                    "version": current,
                    "root": str(root),
                    "kind": kind,
                    "home": str(home),
                    "stamp": record,
                    "behind_by": behind_by,
                }
            )
            + "\n"
        )
    else:
        out.write(f"cos {current}\nROOT: {root} ({kind})\nHOME: {home}\n")
        if record is None:
            out.write("Stamp: none (use cos layout to identify a legacy home)\n")
        else:
            out.write("Stamp: " + ", ".join(f"{key}={value!r}" for key, value in record.items()) + "\n")
        out.write("Behind (release count unavailable)\n" if behind_by is None else "Behind by 0 releases\n")
    return 0
