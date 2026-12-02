"""Read the TOML subset `initiative.toml` uses, the same way on every Python from 3.9.

Python 3.9 has no `tomllib`, and `flat_toml` reads only flat files. This reads a little more:

    [table] and [dotted.table] headers         key = value, bare or "quoted" keys
    strings ("basic" with escapes, 'literal')  integers, true/false
    arrays, on one line or several, trailing comma allowed
    inline tables { k = v, … } on one line     # comments

Anything else (dates, floats, multi-line strings, arrays of tables, dotted keys) is refused with
the line number, rather than read wrongly. Where tomllib exists the tests check both read the same.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

_BARE = re.compile(r"[A-Za-z0-9_-]+")
_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", '"': '"', "\\": "\\"}


class _Text:
    """The document with a cursor; knows the line number for errors."""

    def __init__(self, text: str) -> None:
        self.s, self.i = text, 0

    @property
    def line(self) -> int:
        return self.s.count("\n", 0, self.i) + 1

    def peek(self, n: int = 1) -> str:
        return self.s[self.i:self.i + n]

    def skip_space(self) -> None:                      # spaces and tabs only
        while self.peek() in (" ", "\t"):
            self.i += 1

    def skip_blank(self) -> None:                      # spaces, newlines and comments
        while True:
            self.skip_space()
            c = self.peek()
            if c == "#":
                while self.peek() not in ("", "\n"):
                    self.i += 1
            elif c in ("\n", "\r"):
                self.i += 1
            else:
                return

    def end_of_line(self) -> None:
        self.skip_space()
        if self.peek() == "#":
            while self.peek() not in ("", "\n"):
                self.i += 1
        if self.peek() == "\r":
            self.i += 1
        if self.peek() not in ("", "\n"):
            raise ValueError(f"unexpected text: {self.s[self.i:].splitlines()[0]!r}")
        if self.peek() == "\n":
            self.i += 1


def _key(t: _Text) -> str:
    c = t.peek()
    if c in ('"', "'"):
        return _string(t)
    m = _BARE.match(t.s, t.i)
    if not m:
        raise ValueError("expected a key")
    t.i = m.end()
    return m.group(0)


def _string(t: _Text) -> str:
    if t.peek(3) in ('"""', "'''"):
        raise ValueError("multi-line strings are not supported")
    quote = t.peek()
    t.i += 1
    if quote == "'":
        end = t.s.find("'", t.i)
        nl = t.s.find("\n", t.i)
        if end < 0 or (0 <= nl < end):
            raise ValueError("unterminated string")
        out, t.i = t.s[t.i:end], end + 1
        return out
    out: List[str] = []
    while True:
        c = t.peek()
        if c in ("", "\n"):
            raise ValueError("unterminated string")
        t.i += 1
        if c == '"':
            return "".join(out)
        if c != "\\":
            out.append(c)
            continue
        nxt = t.peek()
        if nxt in _ESCAPES:
            out.append(_ESCAPES[nxt])
            t.i += 1
        elif nxt in ("u", "U"):
            width = 4 if nxt == "u" else 8
            digits = t.s[t.i + 1:t.i + 1 + width]
            if not re.fullmatch(r"[0-9A-Fa-f]{%d}" % width, digits):
                raise ValueError("bad \\u escape")
            out.append(chr(int(digits, 16)))
            t.i += 1 + width
        else:
            raise ValueError(f"bad escape \\{nxt}")


def _value(t: _Text) -> Any:
    c = t.peek()
    if c in ('"', "'"):
        return _string(t)
    if c == "[":
        t.i += 1
        items: List[Any] = []
        while True:
            t.skip_blank()
            if t.peek() == "]":
                t.i += 1
                return items
            items.append(_value(t))
            t.skip_blank()
            if t.peek() == ",":
                t.i += 1
            elif t.peek() != "]":
                raise ValueError("expected , or ] in an array")
    if c == "{":
        t.i += 1
        table: Dict[str, Any] = {}
        t.skip_space()
        if t.peek() == "}":
            t.i += 1
            return table
        while True:
            t.skip_space()
            if t.peek() in ("\n", "\r", "#"):
                raise ValueError("an inline table is on one line only")
            key = _key(t)
            t.skip_space()
            if t.peek() != "=":
                raise ValueError("expected = in an inline table")
            t.i += 1
            t.skip_space()
            if key in table:
                raise ValueError(f"{key} is set twice")
            table[key] = _value(t)
            t.skip_space()
            if t.peek() == ",":
                t.i += 1
            elif t.peek() == "}":
                t.i += 1
                return table
            else:
                raise ValueError("expected , or } in an inline table (one line only)")
    m = re.compile(r"(true|false)(?![A-Za-z0-9_-])").match(t.s, t.i)
    if m:
        t.i = m.end()
        return m.group(1) == "true"
    m = re.compile(r"[+-]?(0|[1-9](_?[0-9])*)(?![0-9A-Za-z_.:-])").match(t.s, t.i)
    if m:
        t.i = m.end()
        return int(m.group(0).replace("_", ""))
    rest = t.s[t.i:].split("\n")[0].split("#")[0].strip()
    raise ValueError(f"unsupported value: {rest!r} (use a quoted string)")


def _header(t: _Text) -> List[str]:
    t.i += 1
    if t.peek() == "[":
        raise ValueError("arrays of tables ([[…]]) are not supported")
    names = []
    while True:
        t.skip_space()
        names.append(_key(t))
        t.skip_space()
        if t.peek() == ".":
            t.i += 1
        elif t.peek() == "]":
            t.i += 1
            return names
        else:
            raise ValueError("expected . or ] in a table header")


def loads(text: str) -> Dict[str, Any]:
    """The document as nested dicts; raises ValueError("line N: …") on anything it can't read."""
    data: Dict[str, Any] = {}
    table = data
    defined: set = set()
    t = _Text(text)
    while True:
        t.skip_blank()
        if not t.peek():
            return data
        line = t.line
        try:
            if t.peek() == "[":
                names = _header(t)
                path: Tuple[str, ...] = tuple(names)
                if path in defined:
                    raise ValueError(f"[{'.'.join(names)}] appears twice")
                defined.add(path)
                table = data
                for name in names:
                    nxt = table.setdefault(name, {})
                    if not isinstance(nxt, dict):
                        raise ValueError(f"{name} is already a value, not a table")
                    table = nxt
            else:
                key = _key(t)
                t.skip_space()
                if t.peek() == ".":
                    raise ValueError("dotted keys are not supported: use a [table]")
                if t.peek() != "=":
                    raise ValueError("expected key = value")
                t.i += 1
                t.skip_space()
                if key in table:
                    raise ValueError(f"{key} is set twice")
                table[key] = _value(t)
            t.end_of_line()
        except ValueError as exc:
            raise ValueError(f"line {line}: {exc}") from None
