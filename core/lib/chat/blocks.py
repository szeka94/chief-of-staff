"""Check the rich blocks an agent shows the owner with the hub's `show` tool.

`validate` is the one rule, for the tool when it is called and for the chat when it reads the call
back from the transcript. The two checks that look outside the call (a file exists, the caller may
see an Attention item) are passed in, so the reader can run it without a hub session.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import Union

import agent_read

MIN_BLOCKS, MAX_BLOCKS = 1, 8
TEXT_MAX, TITLE_MAX, UNIT_MAX, LABEL_MAX, CELL_MAX, NOTE_MAX = 8000, 120, 12, 40, 200, 200
MAX_POINTS, MAX_COLUMNS, MAX_ROWS = 60, 8, 50
CHART_KINDS = ("bars", "line")
TYPES = ("md", "chart", "table", "file", "attention")
ITEM_ID = re.compile(r"[A-Za-z0-9_-]+\.[a-z0-9-]+")  # an Attention item's id, as attention.path_of takes it

Block = dict[str, object]
Cell = Union[str, int, float]
FileCheck = Callable[[str], None]  # raises ValueError when the path can't be shown
ItemCheck = Callable[[str], None]  # raises ValueError when the caller may not show that item


class BlockError(ValueError):
    """A block that can't be shown; the message says which and why, for the agent that sent it."""


def existing_file(path: str) -> None:
    """The file check of a live call: the path is an existing file now (as Attention's `file` field)."""
    if not Path(path).is_file():
        raise BlockError(f"file {path} doesn't exist (or isn't a file)")


def validate(blocks: object, *, check_file: FileCheck, check_item: ItemCheck) -> list[Block]:
    """The blocks, checked and cleaned; a ValueError names the block and the problem in plain words."""
    if not isinstance(blocks, list) or not MIN_BLOCKS <= len(blocks) <= MAX_BLOCKS:
        raise BlockError(f"blocks must be a list of {MIN_BLOCKS} to {MAX_BLOCKS} blocks")
    out = []
    for n, block in enumerate(blocks, 1):
        kind = block.get("type") if isinstance(block, dict) else None
        if not isinstance(block, dict) or kind not in TYPES:
            raise BlockError(f"block {n}: each block is an object whose type is one of {', '.join(TYPES)}")
        try:
            out.append(_CHECKS[str(kind)](block, check_file, check_item))
        except ValueError as exc:
            raise BlockError(f"block {n} ({kind}): {exc}") from None
    return out


def _fields(block: dict[str, object], required: set[str], optional: set[str]) -> None:
    unknown = set(block) - required - optional - {"type"}
    if unknown:
        raise BlockError(f"unknown field(s): {', '.join(sorted(map(str, unknown)))}")
    missing = required - set(block)
    if missing:
        raise BlockError(f"missing field(s): {', '.join(sorted(missing))}")


def _text(value: object, name: str, limit: int, *, required: bool = True, lines: bool = False) -> str:
    """A string without control characters; one line (spaces folded) unless `lines`."""
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise BlockError(f"{name} must be text")
    text = agent_read.CONTROL.sub("", value)  # control characters but tab and newline, lone surrogates, bidi overrides
    text = text.strip() if lines else " ".join(text.split())
    if required and not text:
        raise BlockError(f"{name} is empty")
    if len(text) > limit:
        raise BlockError(f"{name} is {len(text)} characters; at most {limit}")
    return text


def _number(value: object, name: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BlockError(f"{name} must be a finite number")
    try:
        finite = math.isfinite(value)
    except OverflowError:  # an integer too large for a float
        finite = False
    if not finite:
        raise BlockError(f"{name} must be a finite number")
    return value


def _list(value: object, name: str, low: int, high: int) -> list[object]:
    if not isinstance(value, list) or not low <= len(value) <= high:
        size = f"has {len(value)}" if isinstance(value, list) else "is not a list"
        raise BlockError(f"{name} {size}; it takes {low} to {high}")
    return value


def _object(value: object, name: str, required: set[str], optional: set[str]) -> dict[str, object]:
    if not isinstance(value, dict):
        raise BlockError(f"{name} must be an object")
    try:
        _fields(value, required, optional)
    except ValueError as exc:
        raise BlockError(f"{name}: {exc}") from None
    return value


def _md(block: dict[str, object], _file: FileCheck, _item: ItemCheck) -> Block:
    _fields(block, {"text"}, set())
    return {"type": "md", "text": _text(block["text"], "text", TEXT_MAX, lines=True)}


def _chart(block: dict[str, object], _file: FileCheck, _item: ItemCheck) -> Block:
    _fields(block, {"kind", "title", "data"}, {"unit"})
    if block["kind"] not in CHART_KINDS:
        raise BlockError(f"kind must be {' or '.join(CHART_KINDS)}")
    data = []
    for n, raw in enumerate(_list(block["data"], "data", 1, MAX_POINTS), 1):
        point = _object(raw, f"point {n}", {"label", "value"}, set())
        data.append(
            {
                "label": _text(point["label"], f"point {n} label", LABEL_MAX),
                "value": _number(point["value"], f"point {n} value"),
            }
        )
    return {
        "type": "chart",
        "kind": block["kind"],
        "title": _text(block["title"], "title", TITLE_MAX),
        "unit": _text(block.get("unit"), "unit", UNIT_MAX, required=False),
        "data": data,
    }


def _column(raw: object, n: int) -> dict[str, object]:
    column = _object(raw, f"column {n}", {"key", "label"}, {"num", "pill"})
    flags = {}
    for flag in ("num", "pill"):
        value = column.get(flag, False)
        if not isinstance(value, bool):
            raise BlockError(f"column {n} {flag} must be true or false")
        flags[flag] = value
    return {
        "key": _text(column["key"], f"column {n} key", LABEL_MAX),
        "label": _text(column["label"], f"column {n} label", LABEL_MAX),
        **flags,
    }


def _row(raw: object, n: int, keys: list[str]) -> dict[str, Cell]:
    if not isinstance(raw, dict):
        raise BlockError(f"row {n} must be an object of column key -> value")
    unknown = set(raw) - set(keys)
    if unknown:
        raise BlockError(f"row {n}: {', '.join(sorted(map(str, unknown)))} is not a column key")
    row: dict[str, Cell] = {}
    for key in keys:
        if key in raw:
            value = raw[key]
            where = f"row {n} {key}"
            if not isinstance(value, (str, int, float)):
                raise BlockError(f"{where} must be text or a number")
            row[key] = (
                _text(value, where, CELL_MAX, required=False) if isinstance(value, str) else _number(value, where)
            )
    return row


def _table(block: dict[str, object], _file: FileCheck, _item: ItemCheck) -> Block:
    _fields(block, {"columns", "rows"}, {"title"})
    columns = [_column(c, n) for n, c in enumerate(_list(block["columns"], "columns", 1, MAX_COLUMNS), 1)]
    keys = [str(c["key"]) for c in columns]
    if len(set(keys)) != len(keys):
        raise BlockError("two columns have the same key")
    rows = [_row(r, n, keys) for n, r in enumerate(_list(block["rows"], "rows", 1, MAX_ROWS), 1)]
    return {
        "type": "table",
        "title": _text(block.get("title"), "title", TITLE_MAX, required=False),
        "columns": columns,
        "rows": rows,
    }


def _file_block(block: dict[str, object], check_file: FileCheck, _item: ItemCheck) -> Block:
    _fields(block, {"path"}, {"note"})
    path = _text(block["path"], "path", 4096)
    if not Path(path).is_absolute():
        raise BlockError(f"path must be an absolute path, not {path!r}")
    check_file(path)
    return {"type": "file", "path": path, "note": _text(block.get("note"), "note", NOTE_MAX, required=False)}


def _attention(block: dict[str, object], _file: FileCheck, check_item: ItemCheck) -> Block:
    _fields(block, {"id"}, set())
    item = _text(block["id"], "id", 200)
    if not ITEM_ID.fullmatch(item):
        raise BlockError(f"{item!r} is not an Attention item id (like shop.pricing-page)")
    check_item(item)
    return {"type": "attention", "id": item}


_CHECKS: dict[str, Callable[[dict[str, object], FileCheck, ItemCheck], Block]] = {
    "md": _md,
    "chart": _chart,
    "table": _table,
    "file": _file_block,
    "attention": _attention,
}


def _string(limit: int, description: str = "", low: int = 1) -> dict[str, object]:
    out: dict[str, object] = {"type": "string", "minLength": low, "maxLength": limit}
    return {**out, "description": description} if description else out


def _variant(name: str, props: dict[str, object], required: list[str]) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {"type": {"type": "string", "enum": [name]}, **props},
        "required": ["type", *required],
        "additionalProperties": False,
    }


def _array(items: dict[str, object], low: int, high: int) -> dict[str, object]:
    return {"type": "array", "items": items, "minItems": low, "maxItems": high}


_VARIANTS = [
    _variant("md", {"text": _string(TEXT_MAX, "Markdown")}, ["text"]),
    _variant(
        "chart",
        {
            "kind": {"type": "string", "enum": list(CHART_KINDS)},
            "title": _string(TITLE_MAX),
            "unit": _string(UNIT_MAX, "after each value, like EUR or %", 0),
            "data": _array(
                {
                    "type": "object",
                    "properties": {"label": _string(LABEL_MAX), "value": {"type": "number"}},
                    "required": ["label", "value"],
                    "additionalProperties": False,
                },
                1,
                MAX_POINTS,
            ),
        },
        ["kind", "title", "data"],
    ),
    _variant(
        "table",
        {
            "title": _string(TITLE_MAX, low=0),
            "columns": _array(
                {
                    "type": "object",
                    "properties": {
                        "key": _string(LABEL_MAX),
                        "label": _string(LABEL_MAX),
                        "num": {"type": "boolean", "description": "numbers: right-aligned"},
                        "pill": {"type": "boolean", "description": "short states, shown as pills"},
                    },
                    "required": ["key", "label"],
                    "additionalProperties": False,
                },
                1,
                MAX_COLUMNS,
            ),
            "rows": _array(
                {
                    "type": "object",
                    "description": "column key -> text or number",
                    "additionalProperties": {"anyOf": [_string(CELL_MAX, low=0), {"type": "number"}]},
                },
                1,
                MAX_ROWS,
            ),
        },
        ["columns", "rows"],
    ),
    _variant(
        "file",
        {"path": _string(4096, "an absolute path to an existing file"), "note": _string(NOTE_MAX, low=0)},
        ["path"],
    ),
    _variant(
        "attention", {"id": _string(200, "an Attention item's id, like shop.pricing-page (raise returns it)")}, ["id"]
    ),
]
SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "blocks": {
            **_array({"anyOf": _VARIANTS}, MIN_BLOCKS, MAX_BLOCKS),
            "description": "shown in this order: md, chart, table, file or attention blocks",
        }
    },
    "required": ["blocks"],
    "additionalProperties": False,
}
