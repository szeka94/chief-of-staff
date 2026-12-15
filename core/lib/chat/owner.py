"""The chat window's two secrets, and the one Herdr home they are compared in.

The window shows the CLI that the owner is at it with a secret from Herdr's home, which the mod
reads and passes as an argument. There are two, so that the one on a command line all day unlocks
only reading:

- the panel's token (`attention.TOKEN`, the Attention panel's): `say`, and the window's answers
  through attention.py. It is on a command line only for the moment of an owner's click.
- the read token (in READ_FILE): `read` with the conversation, and `traffic`. The window passes it on
  every read while it is open, so anything listing processes as the owner's user may see it; it
  unlocks reading and nothing else.

Both are compared with files in the Herdr home that `install-mod` linked the window into, which it
records in the manager's home (RECORD). Never with a folder the caller's environment names: a
caller whose place has another Herdr home (another HERDR_APP_HOME, or HOME) is not the window, so
a token file it made up somewhere else never counts.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import attention

READ_FILE = "cos-chat-read-token"  # the read token, in Herdr's home beside attention.TOKEN; made by install-mod
RECORD = Path(".signals") / "chat-herdr-home"  # in the manager's home: per machine, never committed


def record(home: Path, herdr: Path) -> None:
    """Remember `herdr` as the Herdr home the window runs in, and make its read token."""
    text = str(herdr.resolve())
    if not text.startswith("/") or "\n" in text or "\r" in text or "\0" in text:
        raise ValueError("the chat window's Herdr home must be one absolute path")
    path = home / RECORD
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file() or path.read_text(encoding="utf-8") != f"{text}\n":
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            tmp = Path(folder) / path.name
            tmp.write_text(f"{text}\n", encoding="utf-8")
            tmp.replace(path)
    attention.make_token(Path(text) / READ_FILE)


def herdr_home(home: Path, caller: Path) -> Path:
    """The Herdr home install-mod recorded, when it is the caller's place's (`caller`) too; else a ValueError."""
    path = home / RECORD
    try:
        text = path.read_text(encoding="utf-8").removesuffix("\n")
    except FileNotFoundError:
        raise ValueError(
            "this home has no Herdr home recorded for the chat window: run core/bin/chat.py install-mod"
        ) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path} can't be read: {exc}") from None
    if not text.startswith("/") or "\n" in text or "\r" in text or "\0" in text:
        raise ValueError(f"{path} must name one absolute folder: run core/bin/chat.py install-mod")
    recorded = Path(text)
    if caller.resolve() != recorded:
        raise ValueError(f"this runs for the Herdr home {caller}, not the chat window's ({recorded})")
    return recorded


def may_read(home: Path, caller: Path, token: str) -> bool:
    """The caller, whose place's Herdr home is `caller`, showed the window's read token."""
    try:
        folder = herdr_home(home, caller)
    except ValueError:
        return False
    return attention.panel_ok(token, folder / READ_FILE)
