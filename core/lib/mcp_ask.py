"""Call one tool of a tool server, the way a Claude session with that server would.

The hub uses it to do a narrow thing for a worker that may not have the server itself.
"""

from __future__ import annotations

import http.client
import json
import os
import selectors
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path
from typing import IO, Any, NamedTuple, Protocol, cast
from urllib.parse import urlsplit

VERSION = "2025-06-18"
TIMEOUT = 90.0  # s for one answer: a server that runs a program may first download it
PAGES = 50
FAILURES = (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException)
HELLO = {"protocolVersion": VERSION, "capabilities": {}, "clientInfo": {"name": "cos", "version": "1"}}
SIZE_MAX = 8 * 1024 * 1024


class Place(NamedTuple):
    """Where a server's program runs, with what environment, and the clock that limits it."""

    folder: Path
    env: Mapping[str, str]
    clock: Callable[[], float]


class _Wire(Protocol):
    def ask(self, message: dict[str, object]) -> dict[str, Any]: ...

    def tell(self, message: dict[str, object]) -> None: ...


class _Web:
    """The streamable HTTP transport: one POST per message, answered in JSON or as events."""

    def __init__(self, server: Mapping[str, Any]) -> None:
        self.at, self.session = urlsplit(str(server["url"])), ""
        self.headers = {str(k): str(v) for k, v in (server.get("headers") or {}).items()}

    def _post(self, message: dict[str, object]) -> str:
        kind = {"http": http.client.HTTPConnection, "https": http.client.HTTPSConnection}[self.at.scheme]
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        headers |= {"MCP-Protocol-Version": VERSION, **self.headers}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        path = (self.at.path or "/") + (f"?{self.at.query}" if self.at.query else "")
        with closing(kind(self.at.netloc.rpartition("@")[2], timeout=TIMEOUT)) as line:
            line.request("POST", path, json.dumps(message).encode(), headers)
            answer = line.getresponse()
            text: str = answer.read(SIZE_MAX).decode()
        if answer.status >= http.client.BAD_REQUEST:
            raise ValueError(f"it answered {answer.status} {answer.reason}")
        self.session = answer.getheader("Mcp-Session-Id") or self.session
        return text

    def tell(self, message: dict[str, object]) -> None:
        self._post(message)

    def ask(self, message: dict[str, object]) -> dict[str, Any]:
        text = self._post(message)
        lines = [line[5:] for line in text.splitlines() if line.startswith("data:")] or [text]
        for line in lines:
            said: dict[str, Any] = json.loads(line)
            if said.get("id") == message["id"]:
                return said
        raise ValueError("no answer in what it sent")


class _Program:
    """The stdio transport: one JSON object a line, both ways."""

    def __init__(self, to: IO[bytes], back: IO[bytes], clock: Callable[[], float]) -> None:
        self.to, self.back, self.clock, self.end, self.rest = to, back, clock, 0.0, b""

    def tell(self, message: dict[str, object]) -> None:
        self.to.write(json.dumps(message).encode() + b"\n")
        self.to.flush()

    def _line(self, ready: selectors.BaseSelector) -> bytes:
        while b"\n" not in self.rest:
            left = self.end - self.clock()
            if left <= 0 or not ready.select(left):
                raise ValueError(f"no answer within {TIMEOUT:.0f} s")
            part = os.read(self.back.fileno(), 1 << 16)
            if not part or len(self.rest) > SIZE_MAX:
                raise ValueError("it ended before it answered")
            self.rest += part
        line, _, self.rest = self.rest.partition(b"\n")
        return line

    def ask(self, message: dict[str, object]) -> dict[str, Any]:
        self.end = self.clock() + TIMEOUT
        self.tell(message)
        with selectors.DefaultSelector() as ready:
            ready.register(self.back, selectors.EVENT_READ)
            while True:
                line = self._line(ready).strip()
                if line.startswith(b"{") and (said := json.loads(line)).get("id") == message["id"]:
                    return cast("dict[str, Any]", said)


@contextmanager
def _open(server: Mapping[str, Any], at: Place) -> Iterator[_Wire]:
    if "url" in server:
        yield _Web(server)
        return
    with (
        tempfile.TemporaryFile() as noise,
        subprocess.Popen(
            [str(server["command"]), *map(str, server.get("args", []))],
            cwd=at.folder,
            env={**at.env, **server.get("env", {})},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=noise,
        ) as process,
    ):
        try:
            yield _Program(*cast("tuple[IO[bytes], IO[bytes]]", (process.stdin, process.stdout)), at.clock)
        finally:
            process.terminate()
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                process.kill()


class Tools:
    """The tools of an open server."""

    def __init__(self, wire: _Wire) -> None:
        self.wire, self.count = wire, 0
        self._ask("initialize", HELLO)
        wire.tell({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _ask(self, method: str, params: Mapping[str, object]) -> dict[str, Any]:
        self.count += 1
        said = self.wire.ask({"jsonrpc": "2.0", "id": self.count, "method": method, "params": dict(params)})
        if "error" in said:
            raise ValueError(f"{method}: {str(said['error'].get('message'))[:500]}")
        return cast("dict[str, Any]", said["result"])

    def listing(self) -> list[dict[str, Any]]:
        """Every tool, as the server describes it."""
        found: list[dict[str, Any]] = []
        cursor = None
        for _ in range(PAGES):
            page = self._ask("tools/list", {"cursor": cursor} if cursor else {})
            found += page["tools"]
            cursor = page.get("nextCursor")
            if not cursor:
                break
        return found

    def result(self, name: str, args: Mapping[str, object]) -> dict[str, Any]:
        """What a tool answers, as it is."""
        return self._ask("tools/call", {"name": name, "arguments": dict(args)})

    def call(self, name: str, args: Mapping[str, object]) -> str:
        """The text a tool answers; an error it reports is raised."""
        result = self.result(name, args)
        text = "\n".join(str(part["text"]) for part in result.get("content", []) if part.get("type") == "text")
        if result.get("isError"):
            raise ValueError(text[:1000])
        return text


@contextmanager
def tools(server: Mapping[str, Any], at: Place) -> Iterator[Tools]:
    """The server's tools, for as long as the block runs. Whatever goes wrong with it is a ValueError."""
    try:
        with _open(server, at) as wire:
            yield Tools(wire)
    except (OSError, KeyError, TypeError, AttributeError, http.client.HTTPException) as exc:
        raise ValueError(f"the tool server failed: {type(exc).__name__}: {exc}") from None
