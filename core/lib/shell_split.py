"""A shell command as the gate reads it: split into plain commands, or refused when it can't be."""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import NamedTuple

# What splits a compound command, as Claude Code's rules.
SEPARATOR = re.compile(r"&&|\|\||\|&|;|\||&|\n")
PLAIN = "write it as plain commands"
CONTROL = {
    "eval",
    "if",
    "then",
    "elif",
    "else",
    "fi",
    "case",
    "esac",
    "for",
    "while",
    "until",
    "do",
    "done",
    "function",
    "{",
    "}",
    "!",
}
SHELL_READS = {"cat", "head", "tail", "wc", "ls", "stat", "grep", "rg", "file"}


class Part(NamedTuple):
    """One plain command: as written, as words, the paths its operands may name, and where it runs."""

    command: str = ""
    words: tuple[str, ...] = ()
    paths: tuple[Path, ...] = ()
    folder: Path | None = None  # after the `cd`s before it; None: where the agent is


def split(command: str) -> list[tuple[str, list[str]]]:
    """Each command in a line with its words; ValueError when it isn't plain commands."""
    # Use Attention's splitter. It does not understand quoting, so refuse a split inside a
    # quoted or escaped word. Redirections, including here-documents, aren't plain commands.
    if not command.strip() or "`" in command or "$(" in command or "\x00" in command:
        raise ValueError(PLAIN)
    parts: list[tuple[str, list[str]]] = []
    text = command.strip().removesuffix(";").rstrip()
    separators = SEPARATOR.findall(text)
    for i, part in enumerate(SEPARATOR.split(text)):
        if i and not part.strip() and separators[i : i + 1] == ["\n"]:
            continue  # A newline can follow another separator without starting a command.
        shell = part
        if re.match(r"[ \t]*terraform[ \t]", part):
            # Skip a trailing comment, not a hash in a word. Keep the text for rule matching.
            comment = re.match(r"""(?:'[^']*'|"(?:[^"\\]|\\.)*"|\\.|[^'"\\])*?[ \t]#""", part)
            if comment:
                shell = part[: comment.end() - 1]
        lexer = shlex.shlex(shell, posix=True, punctuation_chars="()<>|&;")
        lexer.whitespace_split = True
        lexer.commenters = ""
        try:
            words = list(lexer)
        except ValueError:
            raise ValueError(PLAIN) from None
        if not words or any(re.fullmatch(r"[()<>|&;]+", word) for word in words):
            raise ValueError(PLAIN)
        words = unwrapped(words)
        if words:
            words[0] = Path(words[0]).name
        if not words or words[0] in CONTROL:
            raise ValueError(PLAIN)
        parts.append((part.strip(), words))
    return parts


def unwrapped(words: list[str]) -> list[str]:
    """Drop leading VAR=value words and env, command and exec, in place."""
    while words and (
        re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0])
        or Path(words[0]).name in ("env", "command", "exec")
        or words[0] == "--"
    ):
        words.pop(0)
    return words
