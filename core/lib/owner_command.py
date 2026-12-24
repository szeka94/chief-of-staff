"""Whether a command handed to the owner can start: the PATH it gets, and the programs it names.

The owner's pane is a child of Herdr, which a service manager may have started with a short PATH. A
program the asking agent finds is then "command not found" once the owner presses Enter. So the
pane gets the PATH worked out here, and a command whose program isn't on it is refused before
anyone is asked for that Enter.

The reading of the command is deliberately shallow: what can't be told for sure (a variable, a
subshell, a loop, a relative path, a changed PATH) is let through, never refused.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import subprocess
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import NamedTuple

import login_path

# From these on, the line may define or find commands in ways only bash can tell.
OPAQUE = {
    *("eval", "source", ".", "alias", "unalias", "enable", "shopt", "hash", "trap", "function", "coproc"),
    *("if", "then", "elif", "else", "fi", "for", "while", "until", "select", "do", "done", "case", "esac"),
    *("{", "}", "[[", "(("),
}
WRAPPERS = {"command", "exec", "env", "nohup", "time", "!"}  # the program is the next word
PUNCTUATION = ";&|()<>\n"
QUOTED = re.compile(r"\\.|'[^']*'|\"(?:[^\"\\]|\\.)*\"", re.DOTALL)
EXPANSION = re.compile(r"\$[({']|`")  # its quotes nest, or pair, in ways QUOTED doesn't follow
HIDDEN = str.maketrans(dict.fromkeys(PUNCTUATION, "\ue000"))  # punctuation in quotes splits nothing
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\+?=")
NAME = re.compile(r"\[|[\w@%+:.,/~-]+")  # a word bash takes as it is written


class Missing(NamedTuple):
    """A program the command names and the pane's PATH doesn't have."""

    word: str
    sure: bool  # False: another program runs before it and may bring it

    @property
    def unrunnable(self) -> bool:
        """It is a path to something that exists, but not a program that may be run."""
        return "/" in self.word and Path(self.word).expanduser().exists()


def search_path(env: Mapping[str, str]) -> str:
    """The owner's login PATH, then the folders only the asking agent has.

    In that order: the owner's command finds what their own terminal finds, not the wrappers a
    harness puts in front for its agent.
    """
    theirs = [p for p in login_path.read(env).split(os.pathsep) if Path(p).is_absolute()]
    ours = [p for p in env.get("PATH", "").split(os.pathsep) if Path(p).is_absolute()]
    return os.pathsep.join(dict.fromkeys(theirs + ours)) or os.defpath


def missing(command: str, path: str) -> Missing | None:
    """The first program the command names that isn't on `path`; None when all are, or it can't be told."""
    sure = True
    for word in _programs(command):
        if not NAME.fullmatch(word) or ("/" in word and word[0] not in "/~"):
            sure = False  # a variable, or a path from a folder the pane may not be in
            continue
        try:
            kind = _kind(str(Path(word).expanduser()) if word[0] == "~" else word, path)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            return None
        if not kind:
            return Missing(word, sure)
        sure = sure and kind == "builtin"
    return None


def _kind(word: str, path: str) -> str:
    """What bash, which runs the command, takes the word for: file, builtin, keyword, or "" for nothing."""
    asked = ["bash", "--noprofile", "--norc", "-c", 'type -t -- "$1"', "bash", word]
    return subprocess.run(
        asked, env={"PATH": path}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False
    ).stdout.strip()


def _tokens(command: str) -> list[str]:
    """The line's words and punctuation, quotes removed, up to an expansion or a quote that never closes.

    A word cut short by an expansion ends in "`", so that it isn't read as a whole one.
    """
    command = command.replace("\\\n", "")
    if cut := EXPANSION.search(command):
        command = command[: cut.start()] + "`"
    plain = QUOTED.sub(lambda quoted: quoted[0].translate(HIDDEN), command)
    lexer = shlex.shlex(plain, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    tokens: list[str] = []
    with contextlib.suppress(ValueError):  # a quote left open: the words before it still count
        tokens.extend(lexer)
    return tokens


def _programs(command: str) -> Iterator[str]:
    """The word each command of the line starts with, up to where the line stops being plain."""
    tokens = _tokens(command)
    at_start, wrapped = True, False
    for token, following in zip(tokens, [*tokens[1:], ""]):
        if token and set(token) <= set(PUNCTUATION):
            if _ends_reading(token, at_start=at_start):
                return
            if not set(token) & set("<>"):
                at_start, wrapped = True, False
        elif token.startswith(("PATH=", "PATH+=", "#")) or "`" in token:
            return
        elif at_start and not ASSIGNMENT.match(token):
            if token in OPAQUE or token.isdigit() or "(" in following or (wrapped and token.startswith("-")):
                return
            wrapped = at_start = token in WRAPPERS
            if not at_start:
                yield token


def _ends_reading(mark: str, *, at_start: bool) -> bool:
    """A subshell, a here-document, or a redirection where a program's name would be."""
    return bool(set(mark) & set("()")) or "<<" in mark or (at_start and bool(set(mark) & set("<>")))
