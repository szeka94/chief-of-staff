"""Signals bus components and their dependency layers."""

from __future__ import annotations

LAYERS: dict[str, str] = {
    "__init__": "model",
    "event": "model",
    "levels": "model",
    "tags": "model",
    "listeners": "model",
    "log": "store",
    "bookmarks": "store",
    "waiting": "logic",
}
