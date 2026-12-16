"""Read and write the flat TOML the manager keeps (`manager.toml`, `asks/<id>.toml`).

Python 3.9 has no `tomllib`, so this reads the small subset those files use, the same way on every
version: `[section]` headers, `key = value` lines and `#` comments, where a value is a string
("basic", with the usual escapes, or 'literal'), an integer, true/false, or an array of strings on
one line (`["a", 'b']`). Anything else (other arrays, inline tables, dotted keys, multi-line
strings, dates) is refused with the line number, rather than read wrongly. `dumps` writes flat
files only. The reader also accepts `[mcp.<name>]` for the manager's specialist server definitions and
`[view.<pane>]` for its view's panes (core/lib/views/), keeping each under its full section name.
"""

from __future__ import annotations

import re
from typing import Dict, List, Union

Value = Union[str, int, bool, List[str]]
Table = Dict[str, Union[Value, Dict[str, Value]]]

_KEY = re.compile(r"[A-Za-z0-9_-]+")
_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", '"': '"', "\\": "\\"}


def loads(text: str) -> Table:
    """The file as a dict: top-level keys, and one dict per `[section]`."""
    data: Table = {}
    table: Table | dict[str, Value] = data
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if line.startswith("["):
                table = _header(line, data)
                continue
            m = _KEY.match(line)
            rest = line[m.end():].lstrip() if m else ""
            if not m or not rest.startswith("="):
                raise ValueError("expected key = value")
            key = m.group(0)
            if key in table:
                raise ValueError(f"{key} is set twice")
            value, tail = _value(rest[1:].lstrip())
            if tail.strip() and not tail.strip().startswith("#"):
                raise ValueError(f"unexpected text after the value: {tail.strip()!r}")
            table[key] = value
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}") from None
    _check_mcp_root(data)
    return data


def _header(line: str, data: Table) -> dict[str, Value]:
    match = re.fullmatch(r"\[\s*((?:(?:mcp|view)\.)?[A-Za-z0-9_-]+)\s*\]\s*(?:#.*)?", line)
    if not match:
        raise ValueError("only plain [section] headers are supported")
    name = match[1]
    if name in data:
        raise ValueError(f"[{name}] appears twice")
    section: dict[str, Value] = {}
    data[name] = section
    return section


def _check_mcp_root(data: Table) -> None:
    if "mcp" in data and any(key.startswith("mcp.") for key in data):
        raise ValueError("use [mcp.<name>] without a separate mcp key or [mcp] section")


def _value(text: str):
    """(value, the rest of the line)."""
    if text.startswith("["):
        return _array(text)
    if text.startswith('"""') or text.startswith("'''"):
        raise ValueError("multi-line strings are not supported")
    if text.startswith('"'):
        out, i = [], 1
        while i < len(text):
            c = text[i]
            if c == '"':
                return "".join(out), text[i + 1:]
            if c == "\\":
                nxt = text[i + 1:i + 2]
                if nxt in _ESCAPES:
                    out.append(_ESCAPES[nxt])
                    i += 2
                    continue
                if nxt in ("u", "U"):
                    width = 4 if nxt == "u" else 8
                    digits = text[i + 2:i + 2 + width]
                    if not re.fullmatch(r"[0-9A-Fa-f]{%d}" % width, digits):
                        raise ValueError("bad \\u escape")
                    out.append(chr(int(digits, 16)))
                    i += 2 + width
                    continue
                raise ValueError(f"bad escape \\{nxt}")
            out.append(c)
            i += 1
        raise ValueError("unterminated string")
    if text.startswith("'"):
        end = text.find("'", 1)
        if end < 0:
            raise ValueError("unterminated string")
        return text[1:end], text[end + 1:]
    m = re.match(r"(true|false)\b", text)
    if m:
        return m.group(1) == "true", text[m.end():]
    m = re.match(r"[+-]?(0|[1-9](_?[0-9])*)(?![0-9A-Za-z_.:-])", text)
    if m:
        return int(m.group(0).replace("_", "")), text[m.end():]
    raise ValueError(f"unsupported value: {text.split('#')[0].strip()!r} (use a quoted string)")


def _array(text: str):
    """A one-line array of strings: (the list, the rest of the line)."""
    out, rest = [], text[1:].lstrip()
    while not rest.startswith("]"):
        if not rest:
            raise ValueError("an array must close on its own line")
        if not rest.startswith(('"', "'")) or rest.startswith(('"""', "'''")):
            raise ValueError("only arrays of quoted strings are supported")
        item, rest = _value(rest)
        out.append(item)
        rest = rest.lstrip()
        if rest.startswith(","):
            rest = rest[1:].lstrip()
        elif not rest.startswith("]"):
            raise ValueError("expected , or ] in the array")
    return out, rest[1:]


def _dump_value(value: Value) -> str:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return "[" + ", ".join(_dump_value(v) for v in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if not isinstance(value, str):
        raise TypeError(f"only strings, integers, booleans and lists of strings, not {type(value).__name__}")
    out = []
    for c in value:
        if c in ('"', "\\"):
            out.append("\\" + c)
        elif c == "\n":
            out.append("\\n")
        elif c == "\t":
            out.append("\\t")
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append(f"\\u{ord(c):04x}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


def dumps(data: Table) -> str:
    """Top-level keys first, in order, then each section."""
    lines, sections = [], []
    for key, value in data.items():
        if not _KEY.fullmatch(key):
            raise ValueError(f"bad key {key!r}")
        if isinstance(value, dict):
            sections.append((key, value))
        else:
            lines.append(f"{key} = {_dump_value(value)}")
    for name, table in sections:
        if lines:
            lines.append("")
        lines.append(f"[{name}]")
        for key, value in table.items():
            if not _KEY.fullmatch(key) or isinstance(value, dict):
                raise ValueError(f"bad key {key!r} in [{name}]")
            lines.append(f"{key} = {_dump_value(value)}")
    return "\n".join(lines) + "\n"
