"""A shell command as the gate reads it: split into plain commands, or refused when it can't be."""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import NamedTuple

# What splits a compound command, as Claude Code's rules.
SEPARATOR = re.compile(r"&&|\|\||\|&|;|\||&|\n")
PLAIN = "write it as plain commands"
COMMIT_PLAIN = PLAIN + "; in a commit message, use a second -m for each further paragraph"
# Stand-ins for the separators inside a quoted commit message, while the line is split.
_QUOTED = {"\n": "\ue000", "&": "\ue001", ";": "\ue002", "|": "\ue003"}
_RESTORED = {ord(mark): char for char, mark in _QUOTED.items()}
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
    try:
        return [_restored(part, words) for part, words in _split(_masked(command))]
    except ValueError:
        raise ValueError(COMMIT_PLAIN if re.search(r"\bgit\b[^\n]*\bcommit\b", command) else PLAIN) from None


def _masked(command: str) -> str:
    """The line with the separators inside quotes replaced, so that they don't split it.

    Only when the quotes are certain to be the shell's: anything that changes how they read (a comment,
    $'…', ${…}, a bare carriage return) leaves the line as it is, and the split then refuses it.
    """
    if command != command.translate(_RESTORED) or re.search(r"\$['\"{]", command):
        return command
    out, quote, i = [], "", 0
    while i < len(command):
        char = command[i]
        if char == "\\" and quote != "'":
            out.append(command[i : i + 2])
            i += 2
            continue
        comment = char == "#" and (i == 0 or command[i - 1] in " \t\n;&|()")
        if not quote and (comment or char == "\r"):   # shlex takes a carriage return for a space, bash doesn't
            return command
        if char in ("'", '"') and quote in ("", char):
            quote = "" if quote else char
        out.append(_QUOTED.get(char, char) if quote else char)
        i += 1
    return command if quote else "".join(out)


def _restored(part: str, words: list[str]) -> tuple[str, list[str]]:
    """A command with its quoted separators back; ValueError where they aren't in a commit message."""
    marked = [i for i, word in enumerate(words) if word != word.translate(_RESTORED)]
    if marked:
        at = 1
        while words[at : at + 1] == ["-C"]:
            at += 2
        commit = words[0] == "git" and words[at : at + 1] == ["commit"]
        if not commit or not all(i > at and _is_message(words[i - 1], words[i]) for i in marked):
            raise ValueError(PLAIN)
    return part.translate(_RESTORED), [word.translate(_RESTORED) for word in words]


def _is_message(before: str, word: str) -> bool:
    return re.fullmatch(r"-[A-Za-z]*m|--message", before) is not None or word.startswith(("-m", "--message="))


def _split(command: str) -> list[tuple[str, list[str]]]:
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
