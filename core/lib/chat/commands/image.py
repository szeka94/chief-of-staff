"""Keep an image for the composer: the clipboard's (`image clip`) or a dropped file (`image add PATH`)."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

import clock
import paths
from chat import images, owner, reply

NAME = "image"
HELP = "save the clipboard's image (clip) or copy a dropped image (add PATH) where the window can show and send it"


def arguments(parser: ArgumentParser) -> None:
    """clip, or add with the file's path; the output format."""
    parser.add_argument("how", choices=["clip", "add"], help="clip: the clipboard's image; add: the file at PATH")
    parser.add_argument("path", nargs="?", help="with add: the image file to copy")
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """{"path": absolute, "image": the path image() draws, relative to the Herdr home}."""
    herdr_home = owner.window_home(home)
    if args.how == "add":
        if not args.path:
            raise ValueError("add needs the image file's path")
        path = images.add(herdr_home, Path(args.path), now=clock.now())
    else:
        path = images.clip(herdr_home, env=paths.machine()[0], now=clock.now())
    reply(args, {"path": str(path), "image": str(path.relative_to(herdr_home))}, str(path))
    return 0
