"""Say which chat protocol this CLI speaks and whether chat is on in the home."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from pathlib import Path

from chat import VERSION, reply, settings

NAME = "version"
HELP = "the chat protocol and whether [chat] enabled is on"


def arguments(parser: ArgumentParser) -> None:
    """Take only the output format."""
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """Report {"version", "enabled"}; a bad setting is an error (ValueError, for the entry)."""
    on = settings.enabled(home)
    reply(
        args,
        {"version": VERSION, "enabled": on},
        f"chat protocol {VERSION}: " + ("on" if on else "off ([chat] enabled = true in manager.toml turns it on)"),
    )
    return 0
