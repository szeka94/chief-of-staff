"""Paths a search from above leaves out: an initiative's `hidden_paths`.

Naming one is refused, as with a protected folder. A search over a folder above it runs, with the path
excluded: pi agents search through the shell, so the exclusion is added to the `rg` or `grep` command, and
the new command is split again to see that nothing else in it changed. A command that only lists names
(find, tree) runs as it is. Anything else that would read the path on its way is refused.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from policy_paths import Fence, fence_of, relation, where
from shell_split import Part, split

Words = Sequence[str]

_RG, _GREP = frozenset({"rg"}), frozenset({"grep", "egrep", "fgrep"})
_WRAP = re.compile(r"time|nice|timeout|\d+(?:\.\d+)?[smh]?")  # `timeout 20 rg …`
_LISTS = {"find", "fd", "fdfind", "ls", "tree", "du"}
_FIND_ACTS = re.compile(r"-(?:exec|execdir|ok|okdir|delete|fprint0?|fprintf|fls)")
_FD_ACTS = re.compile(r"-[A-Za-z]*[xX].*|--exec.*")
# What may stand beside a command that lists names: nothing that takes names from it and opens them.
_BESIDE = _LISTS | _RG | _GREP | {"cd", "pwd", "echo", "printf", "true", "head", "tail", "cat", "wc", "sort", "uniq"}
_UNSURE = re.compile(r"[*?\[\]{}\\!\x00-\x1f]")  # a name that is a pattern itself

# The options that take a value, and the long ones that don't. An option in neither is not guessed at.
_SHORT = {_RG: "ABCEMTdefgjmrt", _GREP: "ABCDdefm"}
_VALUES = {
    _RG: "after-context before-context color colors context context-separator dfa-size-limit encoding engine "
    "field-context-separator field-match-separator file generate glob hostname-bin hyperlink-format iglob ignore-file "
    "max-columns max-count max-depth max-filesize path-separator pre pre-glob regex-size-limit regexp replace sort "
    "sortr threads type type-add type-clear type-not",
    _GREP: "after-context before-context binary-files context devices directories exclude exclude-dir exclude-from "
    "file group-separator include label max-count regexp",
}
_FLAGS = {
    _RG: "binary block-buffered byte-offset case-sensitive column count count-matches crlf files files-with-matches "
    "files-without-match fixed-strings follow glob-case-insensitive heading hidden ignore-case invert-match json "
    "line-buffered line-number line-regexp max-columns-preview multiline multiline-dotall no-config no-filename "
    "no-heading no-ignore no-ignore-dot no-ignore-exclude no-ignore-files no-ignore-global no-ignore-parent "
    "no-ignore-vcs no-line-number no-messages no-require-git null null-data one-file-system only-matching passthru "
    "pcre2 pretty quiet smart-case stats text trim unrestricted vimgrep with-filename word-regexp",
    _GREP: "basic-regexp byte-offset color colour count dereference-recursive extended-regexp files-with-matches "
    "files-without-match fixed-strings ignore-case initial-tab invert-match line-buffered line-number line-regexp "
    "no-filename no-ignore-case no-messages null null-data only-matching perl-regexp quiet recursive silent text "
    "with-filename word-regexp",
}
_OPENS = {"f", "file", "ignore-file", "exclude-from", "pre"}  # options whose value is a file it reads


class Found(NamedTuple):
    """What a call does with the hidden paths."""

    path: str = ""  # the one it must not reach, "" when it may run
    above: bool = False  # it doesn't name that path, it would come across it
    command: str = ""  # the command to run instead, "" for the call as it is
    left_out: tuple[str, ...] = ()

    def refusal(self) -> str:
        """Why the call may not run, "" when it may."""
        if self.above:
            return (
                f"it would also read {self.path}, a hidden path: search with a plain `rg` or `grep -r`, which "
                "leaves it out (no -R or -L, they follow links)"
            )
        return f"only the owner can allow anything that reaches {self.path}, a hidden path" if self.path else ""

    def applied(self, result: dict[str, object]) -> dict[str, object]:
        """The policy's answer, with the command to run instead when the call is allowed."""
        if not self.command or result["decision"] != "allow":
            return result
        return {**result, "command": self.command, "left_out": list(self.left_out)}


class _Search(NamedTuple):
    """One rg or grep command, read."""

    kind: frozenset[str]
    folders: tuple[str, ...]  # where it looks; none: where it runs
    opens: tuple[str, ...]  # the files its options read
    recurses: bool
    follows: bool  # links too, which can lead to a hidden path under another name
    end: int  # the word its options end at: `--`, or past the last


def review(
    tool: str, args: Mapping[str, object], parts: Sequence[Part], hidden: Sequence[str], *, cwd: Path, home: Path
) -> Found:
    """Whether a call may run beside the hidden paths, and with what change."""
    fences = {path: fence_of(path, home) for path in hidden}
    exclusions: list[list[str]] = [[] for _ in parts]
    left_out: list[str] = []
    for i, part in enumerate(parts):
        search = _read(part.words) if tool == "Bash" else None
        for path, fence in fences.items():
            met = (
                _meets(search, part, cwd, fence)
                if search
                else relation(tool, args, [_named(part) if tool == "Bash" else part], fence, cwd=cwd)
            )
            if met == "in":
                return Found(path)
            if met == "above" and not (tool == "Bash" and _only_lists(part, parts)):
                words = _exclusion(search, part, cwd, fence) if search else []
                if not words:
                    return Found(path, above=True)
                exclusions[i] += [word for word in words if word not in exclusions[i]]
                left_out.append(path)
    if not left_out:
        return Found()
    command = _rewritten(str(args["command"]), parts, exclusions)
    return (
        Found(command=command, left_out=tuple(dict.fromkeys(left_out))) if command else Found(left_out[0], above=True)
    )


def _read(words: Words) -> _Search | None:
    """A plain rg or grep; None for any other command, and for one with an option this doesn't know."""
    at = next((i for i, word in enumerate(words) if not _WRAP.fullmatch(word)), len(words))
    kind = next((kind for kind in (_RG, _GREP) if words[at : at + 1] and Path(words[at]).name in kind), None)
    if kind is None or any(word.startswith("#") for word in words):  # the shell may drop the rest as a comment
        return None
    options, operands, end = _options(words, at + 1, kind)
    if options is None:
        return None
    names = {name for name, _ in options}
    if not names & {"e", "regexp", "f", "file", "files"}:
        operands = operands[1:]
    recurses = (
        kind is _RG
        or bool(names & {"r", "R", "recursive", "dereference-recursive"})
        or any(name in ("d", "directories") and value == "recurse" for name, value in options)
    )
    opens = tuple(value for name, value in options if name in _OPENS)
    follows = bool(names & ({"L", "follow"} if kind is _RG else {"R", "dereference-recursive"}))
    return _Search(kind, tuple(operands), opens, recurses, follows, end)


def _options(words: Words, at: int, kind: frozenset[str]) -> tuple[list[tuple[str, str]] | None, list[str], int]:
    """Its options with their values (None when one can't be read), its operands, and where the options end."""
    values, flags = set(_VALUES[kind].split()), set(_FLAGS[kind].split())
    options: list[tuple[str, str]] = []
    operands: list[str] = []
    while at < len(words):
        word = words[at]
        at += 1
        if word == "--":
            return options, [*operands, *words[at:]], at - 1
        if not word.startswith("-") or word == "-":
            operands.append(word)
            continue
        if word.startswith("--"):
            name, given, value = word[2:].partition("=")
            takes = name in values and not given
            if name not in values | flags:
                return None, [], 0
        else:
            letter = next((i for i, char in enumerate(word) if i and char in _SHORT[kind]), 0)
            options += [(char, "") for char in word[1 : letter or None]]
            if not letter:
                continue
            name, value = word[letter], word[letter + 1 :].removeprefix("=")
            takes = letter == len(word) - 1
        if takes:
            if at == len(words):
                return None, [], 0
            value = words[at]
            at += 1
        options.append((name, value))
    return options, operands, at


def _starts(part: Part, cwd: Path) -> tuple[Path, ...]:
    """Where it may run: after a `cd`, which can also have failed."""
    return tuple(dict.fromkeys((part.folder or cwd, cwd)))


def _meets(search: _Search, part: Part, cwd: Path, fence: Fence) -> str:
    found = set()
    for start in _starts(part, cwd):
        found |= {"in"} & {where(text, start, fence) for text in (*search.folders, *search.opens)}
        found |= {"in"} & {where(".", start, fence, plain=True)}
        if search.recurses:
            found |= {
                "above" if search.follows or "$" in text else where(text, start, fence)
                for text in search.folders or (".",)
            }
    return "in" if "in" in found else "above" if "above" in found else ""


def _named(part: Part) -> Part:
    """A `find` without its tests (-name '*.json' is no path), or with its action but not the {} in it."""
    if part.words[0] != "find":
        return part
    if any(_FIND_ACTS.fullmatch(word) for word in part.words):
        return part._replace(words=tuple(word for word in part.words if word != "{}"))
    tests = next((i for i, word in enumerate(part.words) if i and re.match(r"-[a-z]{2}|[(!]", word)), None)
    words = part.words[:tests]
    return part._replace(words=words, command=shlex.join(words))


def _only_lists(part: Part, parts: Iterable[Part]) -> bool:
    """A command that prints names only, with nothing beside it that could open them."""
    tool, words = part.words[0], part.words[1:]
    acts = {"find": _FIND_ACTS, "fd": _FD_ACTS, "fdfind": _FD_ACTS}.get(tool)
    if tool not in _LISTS or (acts and any(acts.fullmatch(word) for word in words)):
        return False
    return all(other.words[0] in _BESIDE for other in parts)


def _exclusion(search: _Search, part: Part, cwd: Path, fence: Fence) -> list[str]:
    """The words that keep a search out of the path; none when no words are sure to."""
    if search.follows:
        return []
    if search.kind is _RG and (rooted := _rooted(search, part, cwd, fence)):
        # rg reads --iglob after every --glob, and the last match wins.
        return [f"--iglob=!/{rooted}"] if not _UNSURE.search(rooted) else []
    names = list(dict.fromkeys(path.name for path in fence.paths))
    if any(_UNSURE.search(name) for name in names):
        return []
    if search.kind is _RG:
        return [f"--iglob=!{name}" for name in names]
    return [f"--{option}={name}" for name in names for option in ("exclude-dir", "exclude")]


def _rooted(search: _Search, part: Part, cwd: Path, fence: Fence) -> str:
    """The path from where rg runs; "" when rg would not see it under that path (a `..`, a link, a `cd`)."""
    if part.folder not in (None, cwd):
        return ""
    real = cwd.resolve()
    for text in search.folders:
        if re.search(r"^[/~]|\$|(?:^|/)\.\.(?:/|$)|[*?\[{]", text) or (cwd / text).resolve() != real / text:
            return ""
    under = (path.relative_to(root) for path in fence.paths for root in (cwd, real) if root in path.parents)
    return str(next(under, ""))


def _rewritten(command: str, parts: Sequence[Part], exclusions: Sequence[Words]) -> str:
    """The command with each search's exclusions added; "" when it doesn't read back as just that."""
    if "POSIXLY_CORRECT" in command:  # grep would take the added options for files
        return ""
    wanted, out, at = [], "", 0
    for part, added in zip(parts, exclusions):
        search = _read(part.words) if added else None
        end = search.end if search else len(part.words)
        wanted.append([*part.words[:end], *added, *part.words[end:]])
        start = command.find(part.command, at)
        if start < 0:
            return ""
        out += command[at:start]
        at = start + len(part.command)
        out += next(_placed(part.command, added, wanted[-1]), part.command)
    out += command[at:]
    try:
        return out if [words for _, words in split(out)] == wanted else ""
    except ValueError:
        return ""


def _placed(text: str, added: Words, wanted: Words) -> Iterator[str]:
    """The command's text with the words added where it then reads as wanted."""
    for at in (len(text), *(match.start() for match in re.finditer(r"(?<=\s)--(?=\s)", text))):
        new = f"{text[:at].rstrip()} {shlex.join(added)} {text[at:]}".rstrip() if added else text
        try:
            if [words for _, words in split(new)] == [list(wanted)]:
                yield new
        except ValueError:
            continue
