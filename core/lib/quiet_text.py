"""A pull request's text that notifies nobody, whatever Markdown makes of it.

GitHub notifies whoever stands after an `@` in the text it renders, except in code. So every `@` that could
start a name gets a character after it that doesn't show. Code keeps its `@`, as a command is copied from it, but
only where it is code beyond doubt. One doubtful place, and every `@` in the text gets the break.
"""

from __future__ import annotations

import re

BREAK = "@\u200b"
ENCODED = re.compile(r"&#0*64;|&#x0*40;|&commat;", re.IGNORECASE)  # an @ all the same, once it is rendered
MENTION = re.compile(r"(?<![A-Za-z0-9])@(?=\S)")  # after a letter or digit it is an email address
# At the start of a line: inside a list or a quote, a fence can end before its closing line.
FENCE = re.compile(r"(^```[\w+.-]*[ \t]*\n(?:.*\n)*?```+[ \t]*$)", re.MULTILINE)
SPAN = re.compile(r"(`[^`\n]+`)")
# Escaped, doubled or left open, another kind of fence, HTML, or a table, which is cut at each | first.
DOUBT = re.compile(r"`|~~~|<[A-Za-z/!?]")


def _pieces(text: str) -> list[str]:
    """The text cut into prose and code, in turn; whole when any of its code is in doubt."""
    found = []
    for n, piece in enumerate(FENCE.split(text)):
        found += [piece] if n % 2 else SPAN.split(piece)
    prose = "\0".join(found[::2])
    rows = any("`" in line and "|" in line for line in FENCE.sub("", text).split("\n"))
    return [text] if rows or "\\\0" in prose or DOUBT.search(prose) else found


def quiet(text: str) -> str:
    """The text with a break after each `@` that could name somebody. Given its own result, it changes nothing."""
    pieces = _pieces(ENCODED.sub("@", unbroken(text)))
    return "".join(piece if n % 2 else MENTION.sub(BREAK, piece) for n, piece in enumerate(pieces))


def unbroken(text: str) -> str:
    """The text without the breaks `quiet` puts in, as when it was read back from GitHub."""
    return text.replace(BREAK, "@")
