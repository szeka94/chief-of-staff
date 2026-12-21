#!/usr/bin/env python3
"""Carry a space's side panes from one tab to another (views/carry.py).

The space view's header runs it when a manager's face changes between Chat and Terminal.

    carry-panes.py FROM_TAB TO_TAB

Reads Herdr's layout document (`hc connect`, doc.get "herdr-app"), moves the panes, and writes it
back only over the version it read (doc.set): a document changed meanwhile is read again, up to five
times. Prints {"moved": true|false}; exits 1 with a line on stderr when it couldn't.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from views.carry import carry

DOC = "herdr-app"
TRIES = 5
ARGS = 2  # FROM_TAB TO_TAB


class ConflictError(Exception):
    """The document changed since it was read."""


def rpc(method: str, **params: object) -> dict:
    """One request to the core's API (`hc connect`); ConflictError when doc.set finds a newer document."""
    request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {"name": DOC, **params}}
    out = subprocess.run(
        ["hc", "connect"], input=json.dumps(request) + "\n", text=True, capture_output=True, timeout=10, check=True
    )
    reply = json.loads(out.stdout.splitlines()[0])
    error = reply.get("error")
    if error:
        if (error.get("data") or {}).get("kind") == "conflict":
            raise ConflictError
        raise RuntimeError(error.get("message") or "the layout document refused the change")
    return dict(reply.get("result") or {})


def main(argv: list[str]) -> int:
    """Carry the panes; the exit code."""
    if len(argv) != ARGS:
        print("usage: carry-panes.py FROM_TAB TO_TAB", file=sys.stderr)
        return 2
    source, target = argv
    try:
        for _ in range(TRIES):
            got = rpc("doc.get")
            value = got.get("value") or {}
            if not carry(value.get("spaces") or [], source, target):
                print(json.dumps({"moved": False}))
                return 0
            try:
                rpc("doc.set", version=got.get("version"), value=value)
            except ConflictError:
                continue
            print(json.dumps({"moved": True}))
            return 0
        print("the layout kept changing while the panes were carried", file=sys.stderr)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, RuntimeError) as exc:
        print(f"could not carry the panes: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
