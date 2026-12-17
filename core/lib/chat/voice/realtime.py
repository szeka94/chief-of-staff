"""OpenAI's Realtime transcription: the sound goes as it is recorded, and the words come back at once.

They come while the owner is still talking.
The server cuts the speech at pauses and transcribes each part (`server_vad`); at the end the rest
is committed by hand. Parts are kept in the order they began, and the text is them joined, the
part still being transcribed included.
"""

from __future__ import annotations

import base64
import json
import threading
from collections.abc import Callable

from chat.voice import VoiceError, openai_api, ws

PATH = "/v1/realtime?intent=transcription"
MODEL = "gpt-4o-transcribe"
UPGRADED = 101
EMPTY = "input_audio_buffer_commit_empty"  # the end was committed already: nothing is left
SESSION = {
    "type": "transcription",
    "audio": {
        "input": {
            "format": {"type": "audio/pcm", "rate": 24000},
            "transcription": {"model": MODEL},
            "turn_detection": {
                "type": "server_vad",
                "threshold": 0.5,
                "prefix_padding_ms": 300,
                "silence_duration_ms": 400,
            },
        }
    },
}
_PREFIX = "conversation.item.input_audio_transcription."


class Session:
    """One recording's transcription. `append` sound, then `finish` for the whole text."""

    def __init__(self, key: str, on_change: Callable[[], None], opener: ws.Opener = ws.tls) -> None:
        try:
            self._ws = ws.Socket(openai_api.HOST, PATH, {"Authorization": f"Bearer {key}"}, opener)
        except OSError as exc:
            why = openai_api.scrub(str(exc) or type(exc).__name__)
            raise VoiceError(f"OpenAI's API can't be reached: {why}") from None
        if self._ws.status != UPGRADED:
            self._ws.close()
            raise openai_api.refused(self._ws.status, b"")
        self._on_change = on_change
        self._cond = threading.Condition()
        self._order: list[str] = []
        self._parts: dict[str, str] = {}
        self._done: set[str] = set()
        self._closing = False
        self._commits = 0  # answers to our commits: a part committed, or nothing left
        self.error = ""
        self._ws.send(json.dumps({"type": "session.update", "session": SESSION}))
        threading.Thread(target=self._read, name="voice-realtime", daemon=True).start()

    def append(self, pcm: bytes) -> None:
        """More of the recording."""
        if pcm and not self.error:
            self._ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm).decode()}))

    def text(self) -> str:
        """Every part so far, in order."""
        with self._cond:
            return " ".join(t for t in (self._parts.get(i, "").strip() for i in self._order) if t)

    def _part(self, item: object) -> str:
        key = str(item or "")
        if key and key not in self._parts:
            self._order.append(key)
            self._parts[key] = ""
        return key

    def _event(self, ev: dict[str, object]) -> None:
        kind = str(ev.get("type", ""))
        if kind == "input_audio_buffer.committed":
            self._part(ev.get("item_id"))
            self._commits += 1
        elif kind == _PREFIX + "delta":
            key = self._part(ev.get("item_id"))
            self._parts[key] += str(ev.get("delta") or "")
        elif kind == _PREFIX + "completed":
            key = self._part(ev.get("item_id"))
            self._parts[key] = str(ev.get("transcript") or "")
            self._done.add(key)
        elif kind == _PREFIX + "failed":
            self._done.add(self._part(ev.get("item_id")))
            self.error = "OpenAI could not transcribe part of it"
        elif kind == "error":
            err = ev.get("error")
            code = err.get("code") if isinstance(err, dict) else ""
            if code == EMPTY:
                self._commits += 1
            else:
                message = err.get("message") if isinstance(err, dict) else ""
                self.error = f"OpenAI's realtime API said: {openai_api.scrub(str(message or code or 'an error'))}"

    def _read(self) -> None:
        while True:
            try:
                ev = json.loads(self._ws.recv())
            except (ws.ClosedError, OSError, ValueError) as exc:
                with self._cond:
                    if not self._closing and not self.error:
                        why = exc.reason if isinstance(exc, ws.ClosedError) and exc.reason else "the connection ended"
                        self.error = f"OpenAI's realtime API closed: {openai_api.scrub(why)}"
                    self._cond.notify_all()
                self._on_change()
                return
            with self._cond:
                if isinstance(ev, dict):
                    self._event(ev)
                self._cond.notify_all()
            self._on_change()

    def finish(self, timeout: float) -> str:
        """Commit the rest, and wait until every part is transcribed; the whole text, or VoiceError."""
        with self._cond:
            asked = self._commits
        self._ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
        with self._cond:
            finished = self._cond.wait_for(
                lambda: bool(self.error) or (self._commits > asked and set(self._order) <= self._done), timeout
            )
            error = self.error
        if error:
            raise VoiceError(error)
        if not finished:
            raise VoiceError("OpenAI took too long to transcribe it")
        return self.text()

    def close(self) -> None:
        """Hang up; nothing more is sent or heard."""
        with self._cond:
            self._closing = True
        self._ws.close()
