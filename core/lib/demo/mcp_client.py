"""Speak line-delimited MCP without depending on the server implementation."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .model import object_data, string


class LineReader(Protocol):
    """A line source for replies and incoming notifications."""

    def readline(self) -> str:
        """Get the next line, or an empty string at EOF."""


class LineWriter(Protocol):
    """A writable text stream, including synchronous in-memory transports."""

    def write(self, text: str) -> int:
        """Write one wire frame."""

    def flush(self) -> None:
        """Publish buffered frames."""


@dataclass(frozen=True)
class ToolReply:
    """The textual result and outcome of one action."""

    text: str
    is_error: bool = False


class McpClient:
    """One connection with ordered requests and a separate queue of server pushes.

    A live stream supplies a nonblocking poll; a finite in-memory stream can use its reader for both.
    """

    def __init__(
        self,
        reader: LineReader,
        writer: LineWriter,
        log_path: Path,
        clock: Callable[[], float],
        *,
        poll: Callable[[], str] | None = None,
    ) -> None:
        self.reader, self.writer, self.poll = reader, writer, poll or reader.readline
        self.log_path, self.clock = log_path, clock
        self.session = self.role = ""
        self._next_id = 0
        self._pushes: list[dict[str, object]] = []

    def observe(self, kind: str, **fields: object) -> None:
        """Append one observation under this connection's identity."""
        row = {"ts": self.clock(), "session": self.session, "role": self.role, "type": kind, **fields}
        with self.log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _send(self, **fields: object) -> None:
        self.writer.write(json.dumps({"jsonrpc": "2.0", **fields}, ensure_ascii=False) + "\n")
        self.writer.flush()

    def notify(self, method: str, params: Mapping[str, object]) -> None:
        """Send a client notification, without a response id."""
        self._send(method=method, params=dict(params))

    def _push(self, data: dict[str, object]) -> None:
        method, params = string(data.get("method")), object_data(data.get("params", {}))
        self.observe("push", method=method, params=params)
        self._pushes.append({"method": method, "params": params})

    def _request(self, method: str, params: dict[str, object]) -> dict[str, object]:
        self._next_id += 1
        self._send(id=self._next_id, method=method, params=params)
        while line := self.reader.readline():
            data = object_data(json.loads(line))
            if "method" in data and "id" not in data:
                self._push(data)
                continue
            if data.get("id") != self._next_id:
                raise ValueError("unexpected MCP response id")
            if "error" in data:
                raise ValueError(f"MCP {method}: {data['error']}")
            return object_data(data.get("result"))
        raise EOFError(f"hub closed its MCP stream during {method}")

    def connect(self, session: str, role: str, *, bridge: str = "claude") -> dict[str, object]:
        """Initialize MCP and open the chosen channel."""
        self.session, self.role = session, role
        init = self._request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "clientInfo": {"name": "scripted stand-in", "version": "1"},
                "capabilities": {"experimental": {"claude/channel": {}}},
            },
        )
        self.notify("notifications/initialized", {})
        if bridge == "pi":
            self.notify("claude/channel/ready", {})
        self.observe("init", instructions=init.get("instructions", ""))
        return init

    def list_tools(self) -> list[dict[str, object]]:
        """Read the hub's current catalog for this connection."""
        tools = self._request("tools/list", {}).get("tools")
        if not isinstance(tools, list):
            raise TypeError("expected an MCP tool list")
        return [object_data(tool) for tool in tools]

    def call_tool(self, name: str, arguments: Mapping[str, object]) -> ToolReply:
        """Call a tool and log both successful and unsuccessful results."""
        result = self._request("tools/call", {"name": name, "arguments": dict(arguments)})
        content = result.get("content")
        if not isinstance(content, list):
            raise TypeError("expected MCP tool content")
        text = "\n".join(
            string(part.get("text")) for item in content if (part := object_data(item)).get("type") == "text"
        )
        reply = ToolReply(text, is_error=result.get("isError") is True)
        self.observe("result", tool=name, is_error=reply.is_error, text=reply.text, result=result)
        return reply

    def drain_pushes(self) -> list[dict[str, object]]:
        """Return queued and newly available notifications in wire order."""
        while line := self.poll():
            self._push(object_data(json.loads(line)))
        pushes, self._pushes = self._pushes, []
        return pushes
