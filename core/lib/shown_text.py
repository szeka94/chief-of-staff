"""A program's output as a person sees it, without what looks like a secret.

A safety net, not a proof: a secret with no telling name and no usual form stays.
"""

from __future__ import annotations

import re
import string

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
# Anywhere in a name, and the short ones as a word of their own: `DB_PASS`, but not `passed`.
NAME = (
    r"(?:(?:passw(?:or)?d|passphrase|secret|token|credential|session[_-]?id|api[_-]?key|(?:access|private|signing)[_-]?key|jwt)"
    r"[\w.-]{0,60}|(?<![A-Za-z])(?:pass|pwd|key|sig|signature)(?![\w-]))"
)
# In quotes to their end, also escaped ones (JSON in JSON); an open quote goes to the end of the line.
VALUE = r"(?:(?P<q>\\{0,7}[\"'])[^\n]{0,2000}?(?<!\\)(?P=q)|\\{0,7}[\"'][^\n]*|\S+)"
KEY = r"[A-Z ]{0,40}PRIVATE KEY(?: BLOCK)?-----"
WHOLE_KEY = re.compile(rf"-----BEGIN {KEY}[\s\S]*?(?:-----END {KEY}|\Z)")
KEY_END = re.compile(rf"-----END {KEY}")
KEY_GONE = "<redacted private key>"
KEY_RUN = re.compile(r"[A-Za-z0-9+/]{40}")
IN_KEY = string.ascii_letters + string.digits + "+/=\\"
KEY_SHORT = 16  # letters of a key that end a line and make it look like one of a key's
SECRETS = [
    # A header with a sign-in: all of it, whatever the scheme and however many cookies.
    (re.compile(r"(?i)((?:authorization|cookie)[\"'\\]{0,8}\s{0,20}[:=]\s{0,20})[^\n]+"), r"\1<redacted>"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+"), r"\1 <redacted>"),
    (re.compile(r"(?i)\b(basic)\s+[A-Za-z0-9+/=]{8,}"), r"\1 <redacted>"),
    (re.compile(rf"(?i)({NAME}[\"'\\]{{0,8}}\s{{0,20}}(?:=>|[:=]{{1,2}})\s{{0,20}}){VALUE}"), r"\1<redacted>"),
    (re.compile(rf"(?i)({NAME}\s{{1,20}})(?:'[^'\n]{{1,2000}}'|\"[^\"\n]{{1,2000}}\")"), r"\1<redacted>"),
    (re.compile(rf"(?i)((?<![\w-])--?[\w-]{{0,60}}{NAME}\s{{1,20}}){VALUE}"), r"\1<redacted>"),
    (re.compile(r"([?&][\w.\[\]-]{1,60}=)[^\s&#\"']+"), r"\1<redacted>"),
    (re.compile(r"(://)[^\s/:@]{0,200}:\S{0,500}@"), r"\1<redacted>@"),  # user:pass@host
    (
        re.compile(r"\b(?:AKIA|ASIA|AROA|AIDA)[A-Z0-9]{12,}|\b(?:sk|pk|rk|gh[a-z]|gl[a-z]{2,6}|xox[a-z])[-_][\w-]{8,}"),
        "<redacted>",
    ),
    (re.compile(r"(hooks\.slack\.com/[a-z]{1,20}/)[\w/-]+"), r"\1<redacted>"),
    # A signed token, on over the next lines when it stands at the end of one.
    (
        re.compile(
            r"\beyJ[\w-]{8,}(?:[.=][\w-]*){0,4}(?:\n(?:[^\n]{0,80}[\s|])?[\w.=-]{20,}(?=[ \t]*(?:\n|\Z))){0,40}"
        ),
        "<redacted>",
    ),
]
LONG = re.compile(r"[\w-]{32,}|(?<![\w+/=-])[A-Za-z0-9+/]{40}(?![\w+/=-])")  # the second: an AWS secret key
PEOPLE = [
    (re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,5}"), "<email>"),
    (
        re.compile(
            r"\+\d[\d ().-]{6,18}\d|(?<![\w.-])(?:\(\d{3}\) ?|\d{3}[-. ])\d{3}[-. ]\d{4}(?![\w-])"
            r"|(?<![\w.-])0\d{2,3}[-. ]?\d{3}[-. ]?\d{3,4}(?![\w.-])"
        ),
        "<phone>",
    ),
]


def _opaque(found: re.Match[str]) -> str:
    """A long string with both letters and digits is likely a key."""
    word = found.group()
    return "<redacted>" if re.search(r"\d", word) and re.search(r"[A-Za-z]", word) else word


def _like_a_key(line: str) -> bool:
    """Whether a line could be one of a key's, whatever stands before it, and behind it as in JSON."""
    text = line.replace("\\n", " ").replace("\\r", " ").rstrip(" \t\"',;)}]")
    return len(text) - len(text.rstrip(IN_KEY)) >= KEY_SHORT or KEY_RUN.search(line) is not None


def _above(lines: list[str], end: int) -> range:
    """The lines before a key's last one that look like the key's own."""
    first = end - 1
    if first > 0 and _like_a_key(lines[first - 1]):  # the one right before it may be short
        first -= 1
    while first >= 0 and _like_a_key(lines[first]):
        first -= 1
    return range(first + 1, end)


def _without_keys(text: str) -> str:
    """The text without private keys: all from the first line to the last, or to the end when that is missing."""
    lines = WHOLE_KEY.sub(KEY_GONE, text).split("\n")
    for n, line in enumerate(lines):
        if not KEY_END.search(line):
            continue
        *before, after = KEY_END.split(line)
        lines[n] = KEY_GONE.join([*(part.rstrip(IN_KEY) for part in before), after])
        for above in _above(lines, n):
            lines[above] = ""
    return "\n".join(lines)


def redact(text: str) -> str:
    """The text with secret-looking values taken out."""
    text = _without_keys(text)
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return LONG.sub(_opaque, text)


def without_people(text: str) -> str:
    """The text without email addresses and phone numbers."""
    for pattern, replacement in PEOPLE:
        text = pattern.sub(replacement, text)
    return text


def last_lines(text: str, count: int) -> list[str]:
    """The last lines that hold something: escapes stripped, a line's earlier states dropped, redacted."""
    shown = [line.rsplit("\r", 1)[-1].rstrip() for line in ANSI.sub("", text).replace("\r\n", "\n").split("\n")]
    # Redacted before it is cut: a secret can go over several lines. Other line ends (U+2028…) count after it.
    lines = [line for line in redact("\n".join(shown)).splitlines() if line.strip()]
    return ["".join(c if c.isprintable() or c == "\t" else ascii(c)[1:-1] for c in line) for line in lines[-count:]]
