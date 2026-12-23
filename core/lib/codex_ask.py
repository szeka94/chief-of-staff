"""What Codex itself loads in a folder, asked of `codex app-server` over its standard input."""

from __future__ import annotations

import json
import selectors
import subprocess
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

TIMEOUT = 120.0  # s, for all answers together: a tool server may be slow to start
PAGES = 50


class Loaded(NamedTuple):
    """Skill files with their errors, and the tools of each server with whether each declares itself a read."""

    skills: list[Path]
    errors: dict[str, str]  # skill file -> why Codex refused it
    servers: dict[str, dict[str, bool]]


class _Server:
    """One conversation with `codex app-server`: a JSON object a line, both ways."""

    def __init__(self, process: subprocess.Popen[bytes], clock: float) -> None:
        self.process, self.end, self.count, self.rest = process, clock + TIMEOUT, 0, b""

    def _line(self) -> bytes:
        assert self.process.stdout is not None
        with selectors.DefaultSelector() as ready:
            ready.register(self.process.stdout, selectors.EVENT_READ)
            while b"\n" not in self.rest:
                left = self.end - time.monotonic()
                if left <= 0 or not ready.select(left):
                    raise ValueError(f"Codex did not say what it loads within {TIMEOUT:.0f} s")
                part = self.process.stdout.read1(1 << 16)  # type: ignore[attr-defined]
                if not part:
                    raise ValueError("Codex ended before it said what it loads")
                self.rest += part
        line, _, self.rest = self.rest.partition(b"\n")
        return line

    def tell(self, message: dict[str, object]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()

    def ask(self, method: str, params: dict[str, object]) -> dict[str, Any]:
        self.count += 1
        self.tell({"id": self.count, "method": method, "params": params})
        while True:
            said = json.loads(self._line())
            if said.get("id") != self.count or "method" in said:
                continue
            if not isinstance(said.get("result"), dict):
                raise ValueError(f"Codex refused {method}: {str(said.get('error'))[:300]}")
            found: dict[str, Any] = said["result"]
            return found


def _servers(codex: _Server) -> dict[str, dict[str, bool]]:
    found: dict[str, dict[str, bool]] = {}
    cursor = None
    for _ in range(PAGES):
        page = codex.ask("mcpServerStatus/list", {"cursor": cursor} if cursor else {})
        for row in page["data"]:
            tools = row.get("tools") or {}
            found[row["name"]] = {
                name: (tool.get("annotations") or {}).get("readOnlyHint") is True for name, tool in tools.items()
            }
        cursor = page.get("nextCursor")
        if not cursor:
            break
    return found


def loaded(argv: Sequence[str], folder: Path, env: Mapping[str, str]) -> Loaded:
    """Start Codex with a worker's own settings, without a conversation, and list what it has."""
    with subprocess.Popen(
        [*argv, "app-server"],
        cwd=folder,
        env=dict(env),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        try:
            codex = _Server(process, time.monotonic())
            codex.ask("initialize", {"clientInfo": {"name": "cos", "version": "1"}})
            codex.tell({"method": "initialized"})
            rows = codex.ask("skills/list", {"cwds": [str(folder)]})["data"]
            skills = [Path(s["path"]) for row in rows for s in row["skills"] if s.get("enabled") is not False]
            errors = {str(e["path"]): str(e["message"]) for row in rows for e in row.get("errors") or []}
            return Loaded(skills, errors, _servers(codex))
        except (OSError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"Codex answered in a form this check doesn't know: {type(exc).__name__}: {exc}") from None
        finally:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
