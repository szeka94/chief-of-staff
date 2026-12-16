"""How `chat.py voice` reaches the helper: a Unix socket in the private folder, one JSON line each way.

The socket is in the owner's 0700 runtime folder, and the helper also checks that a caller is the
same user. There is one helper for each manager home; a call that finds none starts one.
"""

from __future__ import annotations

import hashlib
import json
import socket
import socketserver
import struct
import threading
from collections.abc import Callable, Sequence
from pathlib import Path

from chat.voice import VoiceError, procs
from chat.voice.clock import Machine
from chat.voice.helper import Helper

LINE_MAX = 1 << 20
CALL_TIMEOUT = 60.0  # a speak call lasts as long as the reply plays
START_WAIT = 3.0  # seconds a new helper gets to answer
TIDY_EVERY = 1.0
_CRED = struct.Struct("3i")  # pid, uid, gid


def socket_path(machine: Machine, home: Path) -> Path:
    """The helper's socket for `home`, in the private folder."""
    tag = hashlib.sha256(str(home.absolute()).encode()).hexdigest()[:12]
    return procs.private(machine) / f"helper-{tag}.sock"


def call(path: Path, request: dict[str, object], timeout: float = CALL_TIMEOUT) -> dict[str, object]:
    """Ask the helper; OSError when there is none, VoiceError for what it refused."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(path))
        s.sendall((json.dumps(request) + "\n").encode())
        reply = s.makefile("rb").readline(LINE_MAX)
    try:
        out = json.loads(reply)
    except ValueError:
        raise VoiceError("the voice helper gave no answer") from None
    if not isinstance(out, dict):
        raise VoiceError("the voice helper gave no answer")
    if out.get("refused"):  # the request itself failed (a state's own "error" is just data)
        raise VoiceError(str(out["refused"]))
    return out


def _answered(path: Path, request: dict[str, object]) -> dict[str, object] | None:
    try:
        return call(path, request)
    except OSError:
        return None


def reach(path: Path, request: dict[str, object], machine: Machine, start: Callable[[], object]) -> dict[str, object]:
    """Ask the helper, starting it first when it isn't there."""
    out = _answered(path, request)
    if out is not None:
        return out
    start()
    stop_at = machine.monotonic() + START_WAIT
    while out is None:
        if machine.monotonic() > stop_at:
            raise VoiceError("the voice helper didn't start")
        machine.sleep(0.02)
        out = _answered(path, request)
    return out


def launch(argv: Sequence[str]) -> None:
    """Start the helper (`chat.py voice helper`) on its own: it outlives the call."""
    procs.detached(argv)


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    helper: Helper
    uid: int
    actions: dict[str, Callable[[dict[str, object]], dict[str, object]]]


class _Handler(socketserver.StreamRequestHandler):
    server: _Server

    def handle(self) -> None:
        cred = self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _CRED.size)
        if _CRED.unpack(cred)[1] != self.server.uid:
            return
        try:
            out = self._answer(json.loads(self.rfile.readline(LINE_MAX)))
        except (ValueError, VoiceError) as exc:
            out = {"refused": str(exc)}
        self.wfile.write((json.dumps(out) + "\n").encode())

    def _answer(self, request: object) -> dict[str, object]:
        if not isinstance(request, dict):
            raise VoiceError("a request is a JSON object")
        action = self.server.actions.get(str(request.get("do")))
        if action is None:
            raise VoiceError(f"no such request: {request.get('do')!r}")
        self.server.helper.used = self.server.helper.p.machine.monotonic()
        return action(request)


def _number(request: dict[str, object], name: str) -> float:
    value = request.get(name, 0)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def actions(helper: Helper, quit_now: threading.Event) -> dict[str, Callable[[dict[str, object]], dict[str, object]]]:
    """What the helper answers."""

    def bye(_r: dict[str, object]) -> dict[str, object]:
        quit_now.set()
        return {"quit": True}

    return {
        "ping": lambda _r: {"ready": True},
        "start": lambda _r: helper.start(),
        "stop": lambda _r: helper.stop(),
        "cancel": lambda _r: helper.cancel(),
        "wait": lambda r: helper.wait(int(_number(r, "after")), _number(r, "timeout")),
        "speak": lambda r: helper.speak(str(r.get("text") or "")),
        "hush": lambda _r: {"stopped": helper.p.hush()},
        "quit": bye,
    }


def serve(helper: Helper, path: Path) -> None:
    """Answer on `path` until told to quit or unused for helper.IDLE; the key goes with the process."""
    if path.exists():
        try:
            call(path, {"do": "ping"}, timeout=1.0)
        except (OSError, VoiceError):
            path.unlink()  # a helper that died left it
        else:
            return  # another helper answers there
    quit_now = threading.Event()
    server = _Server(str(path), _Handler)
    path.chmod(0o600)
    server.helper, server.uid, server.actions = helper, helper.p.machine.uid, actions(helper, quit_now)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
    helper.warm()
    try:
        while not quit_now.wait(TIDY_EVERY):
            if helper.tidy():
                break
    finally:
        server.shutdown()
        server.server_close()
        path.unlink(missing_ok=True)
        helper.cancel()
        helper.forget_key()
