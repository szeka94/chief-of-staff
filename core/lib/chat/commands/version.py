"""Say which chat protocol this CLI speaks and whether chat is on in the home."""

from __future__ import annotations

import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from chat import VERSION, reply, settings

NAME = "version"
HELP = "the chat protocol, and whether [chat] enabled and voice are on"


def arguments(parser: ArgumentParser) -> None:
    """Take only the output format."""
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """Report {"version", "enabled", "voice": {"enabled", "send", "python"?}}; a bad setting raises ValueError.

    A window that finds no "voice" shows no microphone. With voice on, "python" is this interpreter:
    the window runs the voice calls with it, without a launcher in between.
    """
    on = settings.enabled(home)
    spoken = settings.voice(home)
    voice: dict[str, object] = {"enabled": spoken.enabled, "send": spoken.send}
    if spoken.enabled:
        voice["python"] = sys.executable
    reply(
        args,
        {"version": VERSION, "enabled": on, "voice": voice},
        f"chat protocol {VERSION}: " + ("on" if on else "off ([chat] enabled = true in manager.toml turns it on)"),
    )
    return 0
