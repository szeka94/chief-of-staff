"""The hub and its stdio server."""

from __future__ import annotations

from importlib import import_module
from typing import Any

__all__ = ["Hub", "Refused", "Server"]


def __getattr__(name: str) -> Any:
    """Load the session composition only when it is requested, not for the catalog."""
    if name in {"Hub", "Server"}:
        return getattr(import_module("hubtools.server"), name)
    if name == "Refused":
        return import_module("hubtools.base").Refused
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
