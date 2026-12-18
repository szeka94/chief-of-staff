"""Client for an installation's explicitly connected Codex app-server socket."""

from __future__ import annotations

import json
import os
import socket
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from chat.voice import VoiceError, ws

TIMEOUT = 4
SWITCHING_PROTOCOLS = 101
MESSAGE_LIMIT = 4 << 20


class ControlError(ValueError):
    """A failure safe to display without exposing the app-server's private output."""


class Client:
    """One local JSON-RPC connection to an already-running Codex app-server."""

    def __init__(self, wire: ws.Socket, clock: Callable[[], float]) -> None:
        self.wire = wire
        self.clock = clock
        self.request_id = 0

    def write(self, message: dict[str, Any]) -> None:
        """Write one protocol message to the server."""
        self.wire.send(json.dumps(message))

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Return the matching result within the configured deadline."""
        self.request_id += 1
        ident = self.request_id
        self.wire.settimeout(TIMEOUT)
        self.write({"id": ident, "method": method, "params": params})
        deadline = self.clock() + TIMEOUT
        while self.clock() < deadline:
            self.wire.settimeout(max(0.001, deadline - self.clock()))
            event = json.loads(self.wire.recv())
            if not isinstance(event, dict) or event.get("id") != ident or "method" in event:
                continue  # never answer another client's events or an owner approval
            result = event.get("result")
            if not isinstance(result, dict):
                raise ControlError(f"Codex did not accept {method}")
            return result
        raise ControlError(f"Codex did not acknowledge {method}")


def _socket_path(endpoint: Path) -> Path:
    if not endpoint.is_absolute():
        raise ControlError("Codex control needs an absolute local Unix socket path")
    try:
        resolved = endpoint.resolve(strict=True)
        link, endpoint_info = endpoint.lstat(), resolved.stat()
        parents = (endpoint.parent.stat(), resolved.parent.stat())
    except OSError:
        raise ControlError("the configured Codex control socket is unavailable") from None
    if (
        not stat.S_ISSOCK(endpoint_info.st_mode)
        or link.st_uid != os.getuid()
        or endpoint_info.st_uid != os.getuid()
        or any(parent.st_uid != os.getuid() or parent.st_mode & 0o077 for parent in parents)
    ):
        raise ControlError("Codex control needs owner-only directories and a local Unix socket")
    return resolved


@contextmanager
def connect(endpoint: Path, *, clock: Callable[[], float]) -> Iterator[Client]:
    """Attach to a private socket. Never start, load, or resume a server or thread."""
    resolved = _socket_path(endpoint)
    with socket.socket(socket.AF_UNIX) as raw:
        raw.settimeout(TIMEOUT)
        try:
            raw.connect(str(resolved))
            wire = ws.Socket("localhost", "/", {}, opener=lambda *_: raw, max_message=MESSAGE_LIMIT)
        except (OSError, VoiceError):
            raise ControlError("Codex control could not open its Unix connection") from None
        if wire.status != SWITCHING_PROTOCOLS:
            raise ControlError("Codex control rejected its WebSocket upgrade")
        try:
            client = Client(wire, clock)
            client.request(
                "initialize",
                {
                    "clientInfo": {"name": "cos-codex-control", "version": "1"},
                    "capabilities": {"experimentalApi": True},
                },
            )
            client.write({"method": "initialized", "params": {}})
            yield client
        except (ws.ClosedError, TimeoutError):
            raise ControlError("Codex control stopped responding") from None
        finally:
            wire.close()
