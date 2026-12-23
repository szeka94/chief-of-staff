"""Stand between a Codex worker and one tool server: the listed tools pass, nothing else does.

Codex's own tool list doesn't cover a server's resources, templates and prompts, and a server can ask
the client for things too. So Codex starts this instead of the server, and it knows three requests. The
server's definition, which may hold keys, is in a file in the worker's Codex home that the worker can't read.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, Any, NamedTuple

import mcp_ask

FILE = "servers.json"  # in the worker's Codex home, for the owner's eyes only
SHOWN = ("name", "title", "description", "inputSchema", "annotations")
NO_METHOD, FAILED = -32601, -32000


class Server(NamedTuple):
    """A tool server as its launcher defines it, and what a worker may call there."""

    server: dict[str, Any]
    tools: list[str]  # run when the server declares them reads
    checked: list[str]  # run whatever the server declares
    folder: str


def listed(server: Server, offered: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tools a worker may call, of those the server offers."""

    def may(tool: dict[str, Any]) -> bool:
        reads = (tool.get("annotations") or {}).get("readOnlyHint") is True
        return tool["name"] in server.checked or (tool["name"] in server.tools and reads)

    return [{key: tool[key] for key in SHOWN if key in tool} for tool in offered if may(tool)]


class _RefusedError(Exception):
    """An answer that is an error, with its JSON-RPC code."""

    def __init__(self, code: int, why: str) -> None:
        super().__init__(why)
        self.code = code


def _answer(server: Server, tools: mcp_ask.Tools, method: object, params: Mapping[str, Any]) -> dict[str, Any]:
    if method == "ping":
        return {}
    if method not in ("tools/list", "tools/call"):
        raise _RefusedError(NO_METHOD, "this server passes on tools only")
    known = listed(server, tools.listing())
    if method == "tools/list":
        return {"tools": known}
    name = params.get("name")
    if name not in [tool["name"] for tool in known]:
        raise _RefusedError(NO_METHOD, f"no tool {name!r} here")
    result = tools.result(str(name), params.get("arguments") or {})
    content = [part for part in result.get("content", []) if part.get("type") in ("text", "image", "audio")]
    if not content and "structuredContent" in result:
        content = [{"type": "text", "text": json.dumps(result["structuredContent"])}]
    return {"content": content, "isError": bool(result.get("isError"))}


def serve(server: Server, env: Mapping[str, str], clock: Callable[[], float], lines: IO[str], out: IO[str]) -> None:
    """Answer one JSON object a line until Codex closes the stream."""

    def say(mid: object, **said: object) -> None:
        out.write(json.dumps({"jsonrpc": "2.0", "id": mid, **said}) + "\n")
        out.flush()

    with mcp_ask.tools(server.server, mcp_ask.Place(Path(server.folder), env, clock)) as tools:
        for line in lines:
            try:
                said = json.loads(line)
            except ValueError:
                continue
            if not isinstance(said, dict) or "id" not in said or "method" not in said:
                continue
            if said["method"] == "initialize":
                hello = {"protocolVersion": mcp_ask.VERSION, "capabilities": {"tools": {}}}
                say(said["id"], result={**hello, "serverInfo": {"name": "cos-tools", "version": "1"}})
                continue
            try:
                say(said["id"], result=_answer(server, tools, said["method"], said.get("params") or {}))
            except _RefusedError as exc:
                say(said["id"], error={"code": exc.code, "message": str(exc)})
            except mcp_ask.FAILURES as exc:
                say(said["id"], error={"code": FAILED, "message": str(exc)[:1000]})


def read(home: Path, name: str) -> Server:
    """The definition of one server, as the hub wrote it for this worker."""
    return Server(**json.loads((home / FILE).read_text(encoding="utf-8"))[name])


def write(home: Path, servers: Mapping[str, Server]) -> None:
    """Write the definitions for a worker about to start."""
    fresh = home / f"{FILE}.new"
    fresh.unlink(missing_ok=True)
    fresh.touch(mode=0o600)
    fresh.write_text(json.dumps({name: server._asdict() for name, server in servers.items()}), encoding="utf-8")
    fresh.replace(home / FILE)
