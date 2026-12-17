"""The WebSocket client and OpenAI's realtime transcription, against a stand-in server on a socket pair:
nothing leaves the machine."""

from __future__ import annotations

import base64
import json
import socket
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from chat.voice import KeyRefusedError, VoiceError, realtime, ws

KEY_VALUE = "sk-test-0123456789abcdef"


class Server:
    """The far end: it answers the upgrade, then reads the client's frames and sends its own."""

    def __init__(self, status: int = 101) -> None:
        self.mine, theirs = socket.socketpair()
        self.theirs = theirs
        self.status = status
        self.head = b""
        self.upgraded = threading.Event()
        threading.Thread(target=self._upgrade, daemon=True).start()

    def opener(self, host: str, timeout: float) -> socket.socket:
        self.host = host
        return self.theirs

    def _upgrade(self) -> None:
        while b"\r\n\r\n" not in self.head:
            self.head += self.mine.recv(1)
        reason = "Switching Protocols" if self.status == 101 else "Unauthorized"
        self.mine.sendall(f"HTTP/1.1 {self.status} {reason}\r\n\r\n".encode())
        self.upgraded.set()

    def _exact(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            out += self.mine.recv(n - len(out))
        return out

    def read(self) -> tuple[int, bytes]:
        """The client's next frame, unmasked."""
        first, second = self._exact(2)
        self_masked = second & 0x80
        n = second & 0x7F
        if n == 126:
            n = int.from_bytes(self._exact(2), "big")
        elif n == 127:
            n = int.from_bytes(self._exact(8), "big")
        mask = self._exact(4) if self_masked else b""
        assert mask, "a client's frame must be masked"
        return first & 0x0F, ws.unmask(self._exact(n), mask)

    def event(self) -> dict:
        opcode, data = self.read()
        assert opcode == ws.TEXT
        return json.loads(data)

    def send(self, data: bytes, opcode: int = ws.TEXT, fin: bool = True) -> None:
        n = len(data)
        head = bytes([(0x80 if fin else 0) | opcode])
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += bytes([126]) + n.to_bytes(2, "big")
        else:
            head += bytes([127]) + n.to_bytes(8, "big")
        self.mine.sendall(head + data)

    def say(self, **event: object) -> None:
        self.send(json.dumps(event).encode())


class WebSocket(unittest.TestCase):
    def test_the_upgrade_carries_the_key_only_in_its_header(self) -> None:
        far = Server()
        conn = ws.Socket("api.example.com", "/v1/x", {"Authorization": f"Bearer {KEY_VALUE}"}, far.opener)
        self.assertEqual((conn.status, far.host), (101, "api.example.com"))
        head = far.head.decode()
        self.assertTrue(head.startswith("GET /v1/x HTTP/1.1\r\n"))
        for line in ("Upgrade: websocket", "Sec-WebSocket-Version: 13", f"Authorization: Bearer {KEY_VALUE}"):
            self.assertIn(line + "\r\n", head)

    def test_frames_both_ways_short_and_long(self) -> None:
        far = Server()
        conn = ws.Socket("h", "/", {}, far.opener)
        for size in (5, 300, 70000):
            with self.subTest(size=size):
                body = ("x" * size).encode()
                conn.send(body)
                self.assertEqual(far.read(), (ws.TEXT, body))
                far.send(body)
                self.assertEqual(conn.recv(), body.decode())

    def test_fragments_pings_and_a_close(self) -> None:
        far = Server()
        conn = ws.Socket("h", "/", {}, far.opener)
        far.send(b"hel", fin=False)
        far.send(b"ping!", opcode=ws.PING)
        far.send(b"lo", opcode=0)
        self.assertEqual(conn.recv(), "hello")
        self.assertEqual(far.read(), (ws.PONG, b"ping!"))
        far.send(b"\x03\xe8going away", opcode=ws.CLOSE)
        with self.assertRaises(ws.ClosedError) as closed:
            conn.recv()
        self.assertEqual(closed.exception.reason, "going away")


class Realtime(unittest.TestCase):
    def session(self, far: Server) -> tuple[realtime.Session, list[str]]:
        seen: list[str] = []
        holder: list[realtime.Session] = []
        s = realtime.Session(KEY_VALUE, lambda: holder and seen.append(holder[0].text()), far.opener)
        holder.append(s)
        return s, seen

    def test_words_while_talking_then_the_rest_in_order(self) -> None:
        far = Server()
        s, seen = self.session(far)
        update = far.event()
        self.assertEqual(update["type"], "session.update")
        self.assertEqual(update["session"]["audio"]["input"]["transcription"]["model"], "gpt-4o-transcribe")
        self.assertNotIn("language", json.dumps(update))  # the language is detected
        s.append(b"\1\0" * 10)
        sent = far.event()
        self.assertEqual((sent["type"], base64.b64decode(sent["audio"])), ("input_audio_buffer.append", b"\1\0" * 10))
        far.say(type="input_audio_buffer.committed", item_id="a")
        far.say(type="conversation.item.input_audio_transcription.delta", item_id="a", delta="Szia,")
        far.say(type="conversation.item.input_audio_transcription.delta", item_id="a", delta=" hogy")
        done = threading.Thread(target=lambda: self.answer_commit(far))
        done.start()
        self.assertEqual(s.finish(5), "Szia, hogy vagy? And the rest.")
        done.join()
        self.assertIn("Szia, hogy", seen)  # the words came before the end
        s.close()

    def answer_commit(self, far: Server) -> None:
        self.assertEqual(far.event()["type"], "input_audio_buffer.commit")
        far.say(type="input_audio_buffer.committed", item_id="b")
        far.say(type="conversation.item.input_audio_transcription.delta", item_id="b", delta="And the")
        done = "conversation.item.input_audio_transcription.completed"
        far.say(type=done, item_id="a", transcript="Szia, hogy vagy?")
        far.say(type=done, item_id="b", transcript="And the rest.")

    def test_nothing_left_to_commit_is_not_an_error(self) -> None:
        far = Server()
        s, _ = self.session(far)
        far.event()
        far.say(type="input_audio_buffer.committed", item_id="a")
        far.say(type="conversation.item.input_audio_transcription.completed", item_id="a", transcript="All of it.")

        def empty() -> None:
            far.event()
            far.say(type="error", error={"code": realtime.EMPTY, "message": "buffer too small"})

        threading.Thread(target=empty).start()
        self.assertEqual(s.finish(5), "All of it.")

    def test_errors_are_plain_and_never_quote_the_key(self) -> None:
        far = Server()
        s, _ = self.session(far)
        far.event()
        far.say(type="error", error={"code": "invalid_request", "message": f"bad things ({KEY_VALUE})"})
        with self.assertRaises(VoiceError) as caught:
            s.finish(5)
        self.assertIn("OpenAI's realtime API said: bad things (sk-…)", str(caught.exception))
        self.assertNotIn(KEY_VALUE, str(caught.exception))

    def test_a_close_mid_way_is_an_error(self) -> None:
        far = Server()
        s, _ = self.session(far)
        far.event()
        far.send(b"\x03\xe8server going away", opcode=ws.CLOSE)
        with self.assertRaisesRegex(VoiceError, "closed: server going away"):
            s.finish(5)

    def test_a_refused_key(self) -> None:
        with self.assertRaises(KeyRefusedError):
            realtime.Session(KEY_VALUE, lambda: None, Server(status=401).opener)


if __name__ == "__main__":
    unittest.main()
