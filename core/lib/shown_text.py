"""A program's output as a person sees it, without what looks like a secret."""

from __future__ import annotations

import re

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
SECRETS = [
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+"), r"\1 <redacted>"),
    (re.compile(r"(?i)\b(basic)\s+[A-Za-z0-9+/=]{8,}"), r"\1 <redacted>"),
    # key=value or key: value, for the usual secret-bearing names: keep the key, drop the value
    (
        re.compile(
            r"(?i)\b([\w.-]*(?:passw(?:or)?d|passphrase|secret|token|api[_-]?key|credential|authorization|cookie)"
            r"[\w.-]*[\"']?\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|\S+)"
        ),
        r"\1<redacted>",
    ),
    (re.compile(r"(://)[^/\s:@]*:[^/\s@]+@"), r"\1<redacted>@"),  # user:pass@host
    (
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL),
        "<redacted private key>",
    ),
    (re.compile(r"\b(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{32,}"), "<redacted>"),  # long opaque strings
]


def redact(text: str) -> str:
    """The text with secret-looking values taken out."""
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return text


def last_lines(text: str, count: int) -> list[str]:
    """The last lines that hold something: escapes stripped, a line's earlier states dropped, redacted."""
    shown = [line.rsplit("\r", 1)[-1].rstrip() for line in ANSI.sub("", text).replace("\r\n", "\n").split("\n")]
    # Redacted before it is cut: a secret can go over several lines.
    return [line for line in redact("\n".join(shown)).split("\n") if line.strip()][-count:]
