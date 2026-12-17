"""Git commands an allow rule covers only when it names what makes them risky.

`Bash(git diff *)` lets an agent look at its work. It must not also let it read any file on the
machine (`--no-index`), run a program (`git grep -O<program>`) or drop uncommitted work. Such a
command needs a rule that has that word itself.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

from policy_limits import Words, git_args, git_commands, git_folder

_MIN_SHORTENED = 3  # git takes any unambiguous start of a long option: `--har` is `--hard`


class _Losing(NamedTuple):
    """The options that make a git command lose work: long ones, and the letters of short ones."""

    long: tuple[str, ...]
    letters: str = ""


_LOSING = {
    "reset": _Losing(("--hard", "--merge", "--keep")),
    "switch": _Losing(("--force", "--discard-changes", "--force-create"), "fC"),
    "branch": _Losing(("--force",), "DfMC"),
    "worktree": _Losing(("--force",), "f"),
    "rm": _Losing(("--force",), "f"),
    "mv": _Losing(("--force",), "f"),
    "checkout": _Losing(("--force", "--", "--pathspec-from-file", "--ours", "--theirs"), "fBp"),
    "checkout-index": _Losing(("--force",), "f"),
    "restore": _Losing(("--worktree",), "W"),
}


def loses_work(words: Sequence[str], cwd: Path) -> str:
    """The word that makes a git command drop uncommitted work or an unmerged branch ("" when none does).

    An allow rule covers such a command only when the rule has that word itself, so `Bash(git *)`
    or `Bash(git checkout *)` never does. An operand of `checkout` that exists as a file is a path.
    """
    verb, *args = git_args(words) or [""]
    operands = [arg for arg in args if not arg.startswith("-")]
    letters = set("".join(arg[1:] for arg in args if re.fullmatch(r"-[A-Za-z]+", arg)))
    if verb == "stash":
        return "" if operands[:1] in (["list"], ["show"]) else verb
    if verb == "clean":
        return "" if "--dry-run" in args or "n" in letters else verb
    if verb == "restore" and "--staged" not in args and "S" not in letters:
        return verb
    losing = _LOSING.get(verb, _Losing(()))
    found = next((arg for arg in args if _is_option(arg, losing)), "")
    if found or verb != "checkout" or "b" in letters or "--orphan" in args:
        return found
    folder = git_folder(words, cwd)
    paths = len(operands) > 1 or any(os.path.lexists(folder / operand) for operand in operands)
    return operands[-1] if paths else ""


def _is_option(arg: str, options: _Losing) -> bool:
    short = re.fullmatch(r"-[A-Za-z]+", arg) is not None and bool(set(arg[1:]) & set(options.letters))
    return short or _is_long(arg, options.long)


def _is_long(arg: str, options: Sequence[str]) -> bool:
    name = arg.split("=", 1)[0]
    shortened = name.startswith("--") and len(name) >= _MIN_SHORTENED
    return any(name == option or (shortened and option.startswith(name)) for option in options)


# Options that run a program, by verb: no path makes these safe.
_RUNS = {
    "grep": _Losing(("--open-files-in-pager",), "O"),
    "fetch": _Losing(("--upload-pack",)),
    "pull": _Losing(("--upload-pack",)),
    "ls-remote": _Losing(("--upload-pack", "--exec")),
    "clone": _Losing(("--upload-pack",), "u"),
    "archive": _Losing(("--exec",)),
}
_DIFF = _Losing(("--output",), "O")
# Options whose value is a file git reads into what it shows, or writes: fine inside the agent's folder.
_FILES = {
    "diff": _DIFF,
    "log": _DIFF,
    "show": _DIFF,
    "blame": _Losing(("--contents", "--ignore-revs-file"), "S"),
    "commit": _Losing(("--file", "--template"), "Ft"),
    "merge": _Losing(("--file",), "F"),
    "tag": _Losing(("--file",), "F"),
    "notes": _Losing(("--file",), "F"),
}
_ANY_VERB = ("--pathspec-from-file",)


def reaches_out(words: Sequence[str], own: Path, folder: Path) -> str:
    """The word that makes a git command read, write or run something outside the agent's own folder.

    `own` is the folder the agent works in, `folder` the one this command runs in (after a `cd`).
    """
    verb, *args = git_args(words) or [""]
    runs = _RUNS.get(verb, _Losing(()))
    if found := next((arg for arg in args if _is_long(arg, runs.long) or _has_letter(arg, runs.letters)), ""):
        return found
    start = git_folder(words, folder)
    found = next((arg for arg, value in _file_options(verb, args) if _outside(value, start, own)), "")
    if found or verb != "diff":
        return found
    operands = [arg for arg in args if not arg.startswith("-")]
    if "--no-index" in args:
        return "--no-index" if any(_outside(operand, start, own) for operand in operands) else ""
    # Git compares plain files, as with --no-index, once an operand is outside the repository.
    return next((operand for operand in operands if _outside(operand, start, _work_tree(start) or own)), "")


def _has_letter(arg: str, letters: str) -> bool:
    return re.match(r"-[A-Za-z]", arg) is not None and bool(set(arg[1:]) & set(letters))


def _file_options(verb: str, args: Sequence[str]) -> Iterator[tuple[str, str]]:
    """Each option that names a file, as written, with the file."""
    files = _FILES.get(verb, _Losing(()))
    for i, arg in enumerate(args):
        if _is_long(arg, (*files.long, *_ANY_VERB)):
            yield arg, arg.split("=", 1)[1] if "=" in arg else "".join(args[i + 1 : i + 2])
        elif files.letters and (short := re.match(rf"-[A-Za-z]*?[{files.letters}](.*)", arg, re.DOTALL)):
            yield arg, short[1] or "".join(args[i + 1 : i + 2])


def _outside(path: str, folder: Path, own: Path) -> bool:
    if path in ("", "-", "/dev/null"):
        return False
    if path.startswith("~") or re.match(r"\$\w+/|\$\{\w+\}/", path) or re.search(r"\{[^}]*,", path):
        return True  # the shell makes another path of it
    target, root = (folder / path).resolve(), own.resolve()
    return target != root and root not in target.parents


def _work_tree(folder: Path) -> Path | None:
    return next((path for path in (folder, *folder.parents) if os.path.lexists(path / ".git")), None)


def covers(pattern: str, words: Words, own: Path, folder: Path | None = None) -> bool:
    """Whether an allow rule may cover this shell command.

    A git command that loses work, reaches outside the agent's folder, or brings its own settings
    (`-c alias.x='!…'` runs anything), must be named in the rule.
    """
    start = folder or own
    risky = {
        word
        for git in git_commands(words)
        for word in (loses_work(git, start), reaches_out(git, own, start), _own_settings(git))
        if word
    }
    return risky <= set(pattern.split())


def _own_settings(words: Sequence[str]) -> str:
    before = words[1 : len(words) - len(git_args(words))]
    return next(
        (
            word
            for word in before
            if word in ("-c", "--config-env") or word.startswith(("--config-env=", "--exec-path="))
        ),
        "",
    )
