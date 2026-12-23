"""A worker's text for GitHub: it notifies nobody and closes nothing elsewhere, whatever Markdown makes of it.

GitHub notifies whoever stands after an `@` in the text it renders, except in code. So every `@` that could
start a name gets a character after it that doesn't show. Code keeps its `@`, as a command is copied from it, but
only where it is code beyond doubt. One doubtful place, and every `@` in the text gets the break.

A merge closes the issues that its text says it closes, in another repository too. `closes_elsewhere` finds
those where the closing word stands directly before the issue, as GitHub reads them.
"""

from __future__ import annotations

import html
import re

BREAK = "@\u200b"
ENCODED = re.compile(r"&#0*64;|&#x0*40;|&commat;", re.IGNORECASE)  # an @ all the same, once it is rendered
MENTION = re.compile(r"(?<![A-Za-z0-9])@(?=\S)")  # after a letter or digit it is an email address
# Opens at the start of a line only: inside a list or a quote, a fence can end before its closing line.
OPENS, CLOSES_FENCE = re.compile(r"```[\w+.-]*[ \t]*"), re.compile(r" {0,3}```+[ \t]*")
SPAN = re.compile(r"(`[^`\n]+`)")
# Escaped, doubled or left open, in dollar signs (math), another kind of fence, or HTML. \0 stands for the code.
DOUBT = re.compile(r"[\\$]\0|\0\$|\$\$|`|~~~|<[A-Za-z/!?]")
MARKUP = re.compile(r"<!--(?:(?!<!--).)*?-->|</?[a-z][\w-]*(?:\s[^<>]*)?/?>|[\\*`]", re.IGNORECASE | re.DOTALL)
CLOSES = re.compile(
    r"(?<![a-z0-9])(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)(?![a-z0-9])[\s:_~<]{0,20}(?:\[(?:[^\]\n]{0,200}\]\(<?)?)?"
    r"(?:(?:https?://)?(?:[a-z]+\.)?github\.com/([\w.-]{1,100}/[\w.-]{1,100})/[a-z]+/\d+"
    r"|([\w.-]{1,100}/[\w.-]{1,100})#\d+)",
    re.IGNORECASE,
)


def _fences(text: str) -> list[str]:
    """The text cut at its fenced blocks: what is outside and inside one, in turn."""
    parts: list[list[str]] = [[]]
    for line in re.split(r"(?<=\n)", text):
        inside, bare = len(parts) % 2 == 0, line.rstrip("\n")
        if not inside and OPENS.fullmatch(bare):
            parts.append([line])
            continue
        parts[-1].append(line)
        if inside and CLOSES_FENCE.fullmatch(bare):
            parts.append([])
    if len(parts) % 2 == 0:  # never closed: in doubt
        parts[-2:] = [parts[-2] + parts[-1]]
    return ["".join(part) for part in parts]


def _pieces(text: str) -> list[str]:
    """The text cut into prose and code, in turn; whole when any of its code is in doubt."""
    blocks = _fences(text)
    found = [piece for n, block in enumerate(blocks) for piece in ([block] if n % 2 else SPAN.split(block))]
    # A table is cut at each | first, also inside code.
    rows = any("`" in line and "|" in line for block in blocks[::2] for line in block.split("\n"))
    return [text] if rows or DOUBT.search("\0".join(found[::2])) else found


def quiet(text: str) -> str:
    """The text with a break after each `@` that could name somebody. Given its own result, it changes nothing."""
    pieces = _pieces(ENCODED.sub("@", unbroken(text)))
    return "".join(piece if n % 2 else MENTION.sub(BREAK, piece) for n, piece in enumerate(pieces))


def unbroken(text: str) -> str:
    """The text without the breaks `quiet` puts in, as when it was read back from GitHub."""
    return text.replace(BREAK, "@")


def closes_elsewhere(text: str, repo: str) -> str:
    """The first words with which a merge into `repo` would close something in another one; empty for none."""
    plain = MARKUP.sub("", html.unescape(text))
    others = (m for m in CLOSES.finditer(plain) if (m[1] or m[2]).casefold() != repo.casefold())
    return " ".join(next((m[0] for m in others), "").split())
