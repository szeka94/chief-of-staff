"""Register extra cos commands from the framework's command folder."""

from __future__ import annotations

from argparse import ArgumentParser
from pathlib import Path
from types import ModuleType
from typing import Callable


def register(folder: Path, load: Callable[[str], ModuleType], add_parser: Callable[..., ArgumentParser]) -> None:
    """Give each public command its own parser and bind its run function."""
    for path in sorted(folder.glob("[a-z]*.py")):
        if path.is_file():
            command = load(f"commands.{path.stem}")
            parser = add_parser(command.NAME, help=command.HELP)
            command.arguments(parser)
            parser.set_defaults(extra_command=command.run)
