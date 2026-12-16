"""The chat window's two secrets, and the one Herdr home they are compared in.

The window shows the CLI that the owner is at it with a secret from Herdr's home, which the mod
reads and passes as an argument. There are two, so that the one on a command line all day unlocks
only reading:

- the panel's token (`attention.TOKEN`, the Attention panel's): `say`, and the window's answers
  through attention.py. It is on a command line only for the moment of an owner's click.
- the read token (in READ_FILE): `read` with the conversation, and `traffic`. The window uses it on
  every read while it is open, so it never goes on a command line: the window opens the token's
  file as the CLI's stdin (`--read-token-stdin`). It unlocks reading and nothing else.

Both are compared with files in the Herdr home that `install-mod` linked the window into, which it
records in the manager's home (RECORD). Never with a folder the caller's environment names: a
caller whose place has another Herdr home (another HERDR_APP_HOME, or HOME) is not the window, so
a token file it made up somewhere else never counts.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import TextIO

import attention

READ_FILE = "cos-chat-read-token"  # the read token, in Herdr's home beside attention.TOKEN; made by install-mod
TOKEN_LINE_MAX = 256  # a token is 64 hex characters
RECORD = Path(".signals") / "chat-herdr-home"  # in the manager's home: per machine, never committed


def _recorded(home: Path) -> Path | None:
    """The Herdr home recorded for the window; None when there is no record; a ValueError when it is unreadable."""
    path = home / RECORD
    try:
        text = path.read_text(encoding="utf-8").removesuffix("\n")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path} can't be read: {exc}") from None
    if not text.startswith("/") or "\n" in text or "\r" in text or "\0" in text:
        raise ValueError(f"{path} doesn't name one absolute folder")
    return Path(text)


def recordable(home: Path, herdr: Path) -> None:
    """A ValueError unless `herdr` may be recorded: there is no record yet, or it names `herdr` already.

    install-mod needs no token, so it never moves the record: a caller in another Herdr home would
    make its own token files count. Moving the window is the owner's, by deleting the record.
    """
    path = home / RECORD
    try:
        recorded = _recorded(home)
    except ValueError as exc:
        raise ValueError(f"{exc}: delete it yourself, then run core/bin/chat.py install-mod again") from None
    if recorded is not None and recorded != herdr.resolve():
        raise ValueError(
            f"the chat window is recorded for the Herdr home {recorded}, not {herdr.resolve()}: nothing was "
            f"changed. To move it, delete {path} yourself, then run core/bin/chat.py install-mod again"
        )


def record(home: Path, herdr: Path) -> None:
    """Remember `herdr` as the Herdr home the window runs in, and make its read token; never moves a record."""
    recordable(home, herdr)
    text = str(herdr.resolve())
    if not text.startswith("/") or "\n" in text or "\r" in text or "\0" in text:
        raise ValueError("the chat window's Herdr home must be one absolute path")
    path = home / RECORD
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file():
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            tmp = Path(folder) / path.name
            tmp.write_text(f"{text}\n", encoding="utf-8")
            tmp.replace(path)
    attention.make_token(Path(text) / READ_FILE)


def window_home(home: Path) -> Path:
    """The Herdr home install-mod recorded for the window; a ValueError when there is none."""
    recorded = _recorded(home)
    if recorded is None:
        raise ValueError("this home has no Herdr home recorded for the chat window: run core/bin/chat.py install-mod")
    return recorded


def herdr_home(home: Path, caller: Path) -> Path:
    """The Herdr home install-mod recorded, when it is the caller's place's (`caller`) too; else a ValueError."""
    try:
        recorded = _recorded(home)
    except ValueError as exc:
        raise ValueError(f"{exc}: run core/bin/chat.py install-mod") from None
    if recorded is None:
        raise ValueError("this home has no Herdr home recorded for the chat window: run core/bin/chat.py install-mod")
    if caller.resolve() != recorded:
        raise ValueError(f"this runs for the Herdr home {caller}, not the chat window's ({recorded})")
    return recorded


def stdin_token(stream: TextIO | None) -> str:
    """The token on the CLI's stdin, its first line; "" when there is no stdin or nothing on it.

    The window opens the token's file as the CLI's stdin, so the token is never on a command line.
    """
    if stream is None:
        return ""
    try:
        return stream.readline(TOKEN_LINE_MAX).strip()
    except (OSError, ValueError):
        return ""


def may_read(home: Path, caller: Path, token: str) -> bool:
    """The caller, whose place's Herdr home is `caller`, showed the window's read token."""
    try:
        folder = herdr_home(home, caller)
    except ValueError:
        return False
    return attention.panel_ok(token, folder / READ_FILE)
