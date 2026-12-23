"""A program's output as a person sees it, without what looks like a secret.

A safety net, not a proof: a secret with no telling name and no usual form stays.
"""

from __future__ import annotations

import re

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
# Anywhere in a name, and the short ones as a word of their own: `DB_PASS`, but not `passed`.
NAME = (
    r"(?:(?:passw(?:or)?d|passphrase|secret|token|credential|api[_-]?key|(?:access|private|signing)[_-]?key|jwt)"
    r"[\w.-]{0,60}|(?<![A-Za-z])(?:pass|pwd|key|sig|signature)(?![\w-]))"
)
# In quotes to their end, also escaped ones (JSON in JSON); an open quote goes to the end of the line.
VALUE = r"(?:(?P<q>\\{0,7}[\"'])[^\n]{0,2000}?(?<!\\)(?P=q)|\\{0,7}[\"'][^\n]*|\S+)"
BREAK = r"(?:\s|\\[nr])"  # a line's end, also written out in a string
KEY_END = r"-----END [A-Z ]{0,40}PRIVATE KEY-----"
SECRETS = [
    # Only what looks like the key's lines goes: a stray first or last line hides nothing else.
    (
        re.compile(
            rf"-----BEGIN [A-Z ]{{0,40}}PRIVATE KEY-----(?:{BREAK}{{0,4}}[A-Za-z-]{{1,20}}: [^\n]{{0,200}}){{0,5}}"
            rf"(?:{BREAK}{{0,4}}[A-Za-z0-9+/=]{{16,}}){{0,400}}"
            rf"(?:{BREAK}{{0,4}}[A-Za-z0-9+/=]{{0,16}}{BREAK}{{0,4}}{KEY_END})?"
        ),
        "<redacted private key>",
    ),
    (re.compile(rf"\A(?:[A-Za-z0-9+/=]+{BREAK}{{1,4}}){{0,400}}{KEY_END}"), "<redacted private key>"),
    # A header with a sign-in: all of it, whatever the scheme and however many cookies.
    (re.compile(r"(?i)((?:authorization|cookie)[\"'\\]{0,8}\s{0,20}[:=]\s{0,20})[^\n]+"), r"\1<redacted>"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+"), r"\1 <redacted>"),
    (re.compile(r"(?i)\b(basic)\s+[A-Za-z0-9+/=]{8,}"), r"\1 <redacted>"),
    (re.compile(rf"(?i)({NAME}[\"'\\]{{0,8}}\s{{0,20}}[:=]\s{{0,20}}){VALUE}"), r"\1<redacted>"),
    (re.compile(rf"(?i)(--?[\w-]{{0,60}}{NAME}\s{{1,20}}){VALUE}"), r"\1<redacted>"),
    (re.compile(r"([?&][\w.\[\]-]{1,60}=)[^\s&#\"']+"), r"\1<redacted>"),
    (re.compile(r"(://)[^\s/:@]{0,200}:\S{0,500}@"), r"\1<redacted>@"),  # user:pass@host
    (re.compile(r"\b(?:AKIA|ASIA|AROA|AIDA)[A-Z0-9]{12,}|\b(?:sk|pk|rk|gh[a-z]|xox[a-z])[-_][\w-]{8,}"), "<redacted>"),
]
LONG = re.compile(r"[\w-]{32,}")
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


def redact(text: str) -> str:
    """The text with secret-looking values taken out."""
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
