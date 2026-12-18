"""A WebSocket client small enough to read: TLS to one host, text frames out, text frames in.

Only what OpenAI's Realtime API needs (RFC 6455): the upgrade, masked frames from the client,
fragmented and control frames from the server. The key goes only into the upgrade's header.
"""

from __future__ import annotations

import base64
import contextlib
import os
import socket
import ssl
import threading
from collections.abc import Callable

from chat.voice import VoiceError

TEXT, CLOSE, PING, PONG = 0x1, 0x8, 0x9, 0xA
_FIN, _MASKED = 0x80, 0x80
_SHORT, _MEDIUM = 126, 127
_HEAD_MAX = 16384
CONNECT_TIMEOUT = 10.0

Opener = Callable[[str, float], socket.socket]  # (host, timeout) → a connected socket; tests pass one


def unmask(data: bytes, mask: bytes) -> bytes:
    """`data` XORed with the 4-byte `mask` repeated: masks a frame, and unmasks it."""
    if not data:
        return b""
    key = (mask * (len(data) // 4 + 1))[: len(data)]
    return (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(len(data), "big")


def tls(host: str, timeout: float) -> socket.socket:
    """A TLS connection to host:443, its certificate checked."""
    raw = socket.create_connection((host, 443), timeout=timeout)
    return ssl.create_default_context().wrap_socket(raw, server_hostname=host)


class ClosedError(EOFError):
    """The server closed the connection; `reason` is what it said, if anything."""

    def __init__(self, reason: str = "") -> None:
        super().__init__(reason)
        self.reason = reason


class Socket:
    """One WebSocket connection: `send` from any thread, `recv` from one."""

    def __init__(self, host: str, path: str, headers: dict[str, str], opener: Opener = tls, *,
                 max_message: int | None = None) -> None:
        self._s = opener(host, CONNECT_TIMEOUT)
        self._lock = threading.Lock()
        self._max_message = max_message
        nonce = base64.b64encode(os.urandom(16)).decode()
        lines = [f"GET {path} HTTP/1.1", f"Host: {host}", "Upgrade: websocket", "Connection: Upgrade"]
        lines += [f"Sec-WebSocket-Key: {nonce}", "Sec-WebSocket-Version: 13"]
        lines += [f"{name}: {value}" for name, value in headers.items()]
        self._s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            got = self._s.recv(1)
            if not got or len(head) > _HEAD_MAX:
                raise VoiceError("OpenAI's realtime API closed the connection before it opened")
            head += got
        status = head.split(b"\r\n", 1)[0].decode("latin-1")
        parts = status.split(" ")
        self.status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        self._s.settimeout(None)

    def settimeout(self, seconds: float) -> None:
        """Bound subsequent reads and writes on this connection."""
        self._s.settimeout(seconds)

    def send(self, data: str | bytes, opcode: int = TEXT) -> None:
        """One frame, masked as a client's must be."""
        body = data.encode() if isinstance(data, str) else data
        n = len(body)
        if n < _SHORT:
            head = bytes([_FIN | opcode, _MASKED | n])
        elif n < 1 << 16:
            head = bytes([_FIN | opcode, _MASKED | _SHORT]) + n.to_bytes(2, "big")
        else:
            head = bytes([_FIN | opcode, _MASKED | _MEDIUM]) + n.to_bytes(8, "big")
        mask = os.urandom(4)
        masked = unmask(body, mask)  # the same XOR both ways
        with self._lock:
            self._s.sendall(head + mask + masked)

    def _exact(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            got = self._s.recv(n - len(out))
            if not got:
                raise ClosedError("the connection ended")
            out += got
        return bytes(out)

    def recv(self) -> str:
        """The next text message; pings are answered, a close raises ClosedError."""
        parts = bytearray()
        while True:
            first, second = self._exact(2)
            opcode, n = first & 0x0F, second & 0x7F
            if n == _SHORT:
                n = int.from_bytes(self._exact(2), "big")
            elif n == _MEDIUM:
                n = int.from_bytes(self._exact(8), "big")
            if self._max_message is not None and n + len(parts) > self._max_message:
                raise ClosedError("the message exceeds the configured limit")
            data = self._exact(n)
            if opcode == PING:
                self.send(data, PONG)
                continue
            if opcode == CLOSE:
                raise ClosedError(data[2:].decode("utf-8", "replace"))
            if opcode == PONG:
                continue
            parts += data
            if first & _FIN:
                return parts.decode("utf-8", "replace")

    def close(self) -> None:
        """Say goodbye and close; never raises."""
        with contextlib.suppress(OSError):
            self.send(b"\x03\xe8", CLOSE)
        with contextlib.suppress(OSError):
            self._s.close()
