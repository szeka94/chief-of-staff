"""The owner's chat with the manager and the initiative managers, behind `[chat] enabled`.

`core/bin/chat.py` runs the commands in `commands/`; the window (`core/herdr/chat/`) calls it. A
command answers with one JSON object on stdout when given --json, plain text without; `reply` and
`fail` are those two answers.
"""

from __future__ import annotations

import json
import sys
from argparse import Namespace
from collections.abc import Mapping

VERSION = 3  # what `version --json` reports; the window checks it against its own


def reply(args: Namespace, record: Mapping[str, object], text: str) -> None:
    """Print a command's answer: the record as JSON with --json, else the text."""
    sys.stdout.write((json.dumps(record, ensure_ascii=False) if getattr(args, "json", False) else text) + "\n")


def fail(args: Namespace, why: str) -> int:
    """Report a failure in plain words, {"error": why} with --json; the exit code is 1."""
    if getattr(args, "json", False):
        sys.stdout.write(json.dumps({"error": why}, ensure_ascii=False) + "\n")
    else:
        sys.stderr.write(f"chat: {why}\n")
    return 1
