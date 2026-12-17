"""Folders no pi agent may touch, wherever it starts: an initiative's `protected_paths`.

Pure checks over calls policy.py has already split. A file tool, a shell command or an MCP tool that
names the folder is a hit, and so is a search or a recursive command over a folder above it. Like the
other limits this catches a call that says what it does; a program the agent runs can still open it.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path
from typing import NamedTuple

from policy_limits import SHELLS, TALK, git_args, git_commands, git_folder, strings
from shell_split import SHELL_READS, Part, split

Words = Sequence[str]

_SEARCHES = {"grep", "egrep", "fgrep", "zgrep", "rg", "ag", "ack", "fd", "fdfind"}  # a pattern, then folders
_GREPS = {"grep", "egrep", "fgrep", "zgrep"}  # these need -r to go into a folder
_WALKS = {"find", "tree", "du", "tar", "zip", "7z", "rsync", "scp", "cp", "mv", "rm", "ls", "diff", "chmod", "chown"}
_WITH_R = {"cp", "rm", "ls", "diff", "chmod", "chown", "scp"}
_TO_LAST = {"cp", "mv", "rsync", "scp"}  # the last operand is where it goes
_SAYS = {"echo", "printf"}
_CODE = ("command", "code", "script", "function")
_FILE_TOOLS = ("Read", "Grep", "Glob", "LS", "Edit", "Write")
_HAS_PATTERN = re.compile(r"-[A-Za-z]*[ef].*|--(?:regexp|file|files)(?:=.*)?")
_RECURSES = re.compile(r"-[A-Za-z]*[rR][A-Za-z]*|--(?:dereference-)?recursive|--directories=recurse")
_RECURSES_OWN = {  # -r is another option in ls, and -a means it in cp
    "ls": re.compile(r"-[A-Za-z]*R[A-Za-z]*|--recursive"),
    "cp": re.compile(r"-[A-Za-z]*[rRa][A-Za-z]*|--recursive|--archive"),
}
_WHOLE_FOLDER = {"--no-index", "--untracked", "--no-exclude-standard"}


class Fence(NamedTuple):
    """One protected folder, as it was given and with its links followed, and the owner's home."""

    paths: tuple[Path, ...]
    home: Path


def valid_path(path: object) -> bool:
    """An absolute, plain path that isn't the root."""
    return isinstance(path, str) and path.startswith("/") and os.path.normpath(path) == path != "/"


def usable(path: str, keep: Iterable[Path]) -> str:
    """A folder or file given to `policy.py protect`, or ValueError when protecting it makes no sense."""
    found = os.path.normpath(Path(path).expanduser())
    if not valid_path(found) or not os.path.lexists(found):
        raise ValueError(f"{path}: give the full path of a folder or file that exists")
    real = Path(found).resolve()
    if any(real == own or real in own.parents for own in (folder.resolve() for folder in keep)):
        raise ValueError(f"{path} holds the initiative's own folder: name the folder inside it")
    return found


def over(
    tool: str, args: Mapping[str, object], parts: Sequence[Part], paths: Sequence[str], *, cwd: Path, home: Path
) -> str:
    """The protected folder this call touches, "" for none."""
    return next((path for path in paths if relation(tool, args, parts, fence_of(path, home), cwd=cwd)), "")


def fence_of(path: str, home: Path) -> Fence:
    """A protected or hidden path, ready to compare calls with."""
    return Fence(tuple(dict.fromkeys((Path(path), Path(path).resolve()))), home)


def relation(tool: str, args: Mapping[str, object], parts: Sequence[Part], fence: Fence, *, cwd: Path) -> str:
    """Whether a call names what is fenced ("in"), would come across it from above ("above"), or neither ("")."""
    if tool == "Bash":
        found = {_command(part.command, part.words, part.folder or cwd, fence) for part in parts}
        return "in" if "in" in found else "above" if "above" in found else ""
    if tool in _FILE_TOOLS:
        return _file_tool(tool, args, parts, fence)
    return _mcp(args, cwd, fence)


def named(text: str, paths: Sequence[str], folder: Path, home: Path) -> str:
    """The protected folder a rule or a script writes out, "" for none."""
    return next((path for path in paths if _written(text, folder, Fence((Path(path),), home))), "")


def _file_tool(tool: str, args: Mapping[str, object], parts: Sequence[Part], fence: Fence) -> str:
    search = tool in ("Grep", "Glob")
    found = {where(str(path), Path("/"), fence, plain=True) for part in parts for path in part.paths}
    if "in" in found or (search and "above" in found):
        return "in" if "in" in found else "above"
    patterns = [args.get(key) for key in (("pattern", "glob") if tool == "Glob" else ("glob",))] if search else []
    starts = [path for part in parts for path in part.paths]
    named = any(where(p, start, fence) == "in" for p in patterns if isinstance(p, str) for start in starts)
    return "in" if named else ""


def _mcp(args: Mapping[str, object], cwd: Path, fence: Fence) -> str:
    code = {key: value for key, value in args.items() if key in _CODE}
    if any(_written(text, cwd, fence) for text in strings(code)):
        return "in"
    found = ""
    for text in strings(args):
        path = text.removeprefix("file://")
        place = where(path, cwd, fence, plain=True) if path and not re.search(r"\s", path) else ""
        # A tool given a folder above it, by its full path, reads or indexes what is inside.
        if place == "in":
            return place
        if place == "above" and path.startswith(("/", "~/")) and path.strip("/"):
            found = place
    return found


def _command(command: str, words: Words, folder: Path, fence: Fence) -> str:
    if where(".", folder, fence, plain=True) == "in":
        return "in"
    if words[0] in SHELLS and (scripts := [word for word in words[1:] if re.search(r"\s", word)]):
        found = {_script(script, folder, fence) for script in scripts}
        return "in" if "in" in found else "above" if "above" in found else ""
    if words[0] in _SAYS:
        return ""
    starts = {folder, *(git_folder(git, folder) for git in git_commands(words))}
    if any(where(text, start, fence) == "in" for text in _candidates(words) for start in starts):
        return "in"
    runs_code = words[0] not in SHELL_READS | _SEARCHES and tuple(words[:2]) not in TALK
    if runs_code and _written(command, folder, fence):
        return "in"
    return "above" if _walks_above(words, folder, fence) else ""


def _script(script: str, folder: Path, fence: Fence) -> str:
    """A `sh -c` script, command by command; one that can't be split, by what it writes out."""
    try:
        parts = split(script)
    except ValueError:
        return "in" if _written(script, folder, fence) else ""
    found = set()
    for command, words in parts:
        found.add(_command(command, words, folder, fence))
        folder = after_cd(words, folder, fence.home)
    return "in" if "in" in found else "above" if "above" in found else ""


def after_cd(words: Words, folder: Path, home: Path) -> Path:
    """The folder the next command runs in."""
    if words[0] not in ("cd", "pushd"):
        return folder
    target = next((word for word in words[1:] if not word.startswith("-")), "~")
    return Path(os.path.normpath(folder / _expanded(target, folder, home)))


def _candidates(words: Words) -> Iterator[str]:
    """What in a command may be a path: each operand, and the pieces of --file=x, -fx, HEAD:x and @x."""
    skip = _pattern_at(words)
    for i, word in enumerate(words[1:], 1):
        if i == skip:
            continue
        yield word
        if re.match(r"-[A-Za-z].", word):
            yield word[2:]
        yield from (piece for piece in re.split(r"[=:@,]", word.replace("file://", "")) if piece)


def _pattern_at(words: Words) -> int:
    """Where a search has its pattern, which is no path; 0 when it has none."""
    if words[0] not in _SEARCHES or any(_HAS_PATTERN.fullmatch(word) for word in words[1:]):
        return 0
    return next((i for i, word in enumerate(words[1:], 1) if not word.startswith("-")), 0)


def _walks_above(words: Words, folder: Path, fence: Fence) -> bool:
    for git in git_commands(words):
        verb, *args = git_args(git) or [""]
        forced = verb == "add" and any(re.fullmatch(r"-[A-Za-z]*f[A-Za-z]*|--force", arg) for arg in args)
        if verb == "clean" or forced or _WHOLE_FOLDER & set(args):
            return _above(_operands(("grep" if verb == "grep" else verb, *args)), git_folder(git, folder), fence)
    if words[0] in SHELL_READS - _SEARCHES - _WALKS:
        return False
    start = next((i for i, word in enumerate(words) if Path(word).name in _SEARCHES | _WALKS), None)
    if start is None:
        return False
    walk = (Path(words[start]).name, *words[start + 1 :])
    recurses = _RECURSES_OWN.get(walk[0], _RECURSES)
    if walk[0] in _GREPS | _WITH_R and not any(recurses.fullmatch(word) for word in walk[1:]):
        return False
    return _above(_operands(walk), folder, fence)


def _operands(words: Words) -> list[str]:
    skip = _pattern_at(words)
    found = [word for i, word in enumerate(words[1:], 1) if i != skip and not word.startswith("-")]
    return (found[:-1] if words[0] in _TO_LAST and found[1:] else found) or ["."]


def _above(operands: Iterable[str], folder: Path, fence: Fence) -> bool:
    return any(where(operand, folder, fence) for operand in operands)


def _expanded(text: str, folder: Path, home: Path) -> str:
    text = re.sub(r"^(?:~|\$HOME\b|\$\{HOME\})(?=/|$)", lambda _: str(home), text)
    return re.sub(r"^(?:\$PWD\b|\$\{PWD\})(?=/|$)", lambda _: str(folder), text)


def where(text: str, folder: Path, fence: Fence, *, plain: bool = False) -> str:
    """Whether a path, or the shell pattern for one, is "in" the folder, "above" it, or neither ("")."""
    text = _expanded(text, folder, fence.home)
    if text.startswith("$") or "\x00" in text:
        return ""
    if not plain:
        text = re.sub(r"\{[^{}]*\}|\$\w+|\$\{\w+\}", "*", text)
    full = Path(os.path.normpath(folder / text))
    forms = {full} if set(text) & set("*?[") and not plain else {full, full.resolve()}
    found = {_relation(form.parts, path.parts, plain=plain) for form in forms for path in fence.paths}
    return "in" if "in" in found else "above" if "above" in found else ""


def _relation(path: Sequence[str], fence: Sequence[str], *, plain: bool) -> str:
    same = all(a == b or (not plain and fnmatchcase(b, a)) for a, b in zip(path, fence))
    return "" if not same else "in" if len(path) >= len(fence) else "above"


def _written(text: str, folder: Path, fence: Fence) -> bool:
    """Whether a script or rule has the folder in it: in full, from the home, or from where it runs."""
    for path in fence.paths:
        full = [re.escape(str(path))]
        if fence.home in path.parents:
            full.append(r"(?:~|\$HOME|\$\{HOME\})/" + re.escape(str(path.relative_to(fence.home))))
        near = re.escape(os.path.relpath(path, folder))
        if re.search(rf"(?<![\w.-])(?:{'|'.join(full)})(?![\w.-])|(?<![\w./-])(?:\./)?{near}/", text):
            return True
    return False
