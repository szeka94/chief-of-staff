"""Find the chat commands by listing their folder: adding a command is adding one file.

Each `[a-z]*.py` here has NAME, HELP, `arguments(parser)` and `run(args, home) -> int`. It adds its
own --json, and answers through `chat.reply` and `chat.fail`.
"""

from __future__ import annotations

from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

FOLDER = Path(__file__).resolve().parent


def register(
    load: Callable[[str], ModuleType], add_parser: Callable[..., ArgumentParser], folder: Path = FOLDER
) -> None:
    """Give each command its own parser and bind its run function as `chat_command`."""
    for path in sorted(folder.glob("[a-z]*.py")):
        if path.is_file():
            command = load(f"chat.commands.{path.stem}")
            parser = add_parser(command.NAME, help=command.HELP)
            command.arguments(parser)
            parser.set_defaults(chat_command=command.run)
