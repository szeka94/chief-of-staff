"""The voice helper: one process for a manager home, started with the chat window.

It keeps the voice key in memory, so a press records at once.
It opens no microphone until `start`, and closes it at `stop` or `cancel`. While it records, the
sound goes to OpenAI's realtime transcription as it comes, and the words so far are in `text`; at
`stop` the rest is transcribed. If the realtime session can't be had or breaks, the whole recording
is transcribed at once instead. The window follows it with `wait`. The sound is held in memory
only and dropped when the text is in; the text is forgotten FORGET seconds later.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from chat.voice import MAX_SECONDS, KeyRefusedError, VoiceError, recorder
from chat.voice.clock import Machine

FORGET = 120  # seconds a finished text waits for the window
IDLE = 3600  # seconds unused before the helper ends, and the key leaves memory
FINISH_WAIT = 15.0  # seconds the last words may take after the stop
KEY_WAIT = 30.0  # seconds a key fetch may take
WAIT_MAX = 8.0  # the longest a `wait` call is held
SEND_EVERY = 0.05  # seconds between sends to the realtime session


class Words(Protocol):
    """A realtime transcription (realtime.Session, or a test's stand-in)."""

    error: str

    def append(self, pcm: bytes) -> None:
        """Send more of the recording."""

    def text(self) -> str:
        """The words so far."""

    def finish(self, timeout: float) -> str:
        """The whole text, once the rest is transcribed."""

    def close(self) -> None:
        """Hang up."""


@dataclass(frozen=True)
class Parts:
    """What the helper works with: the real ones, or a test's stand-ins."""

    machine: Machine
    read_key: Callable[[], str]
    capture: Callable[[Callable[[], None]], recorder.Capture]
    session: Callable[[str, Callable[[], None]], Words]
    transcribe: Callable[[bytes, str], str]  # a WAV, the key → its words, all at once
    speech: Callable[[str, str], bytes]  # text, the key → a WAV
    play: Callable[[bytes], bool]
    hush: Callable[[], int]


class Helper:
    """The state the window follows: phase idle → recording → transcribing → done or error."""

    def __init__(self, parts: Parts) -> None:
        self.p = parts
        self._cond = threading.Condition()
        self.version = 0
        self.run = 0
        self.phase = "idle"
        self.text = ""
        self.error = ""
        self.seconds = 0.0
        self.latency_ms = 0
        self._capture: recorder.Capture | None = None
        self._words: Words | None = None
        self._key = ""
        self._key_error = ""
        self._fetching = False
        self._stopped_at = 0.0
        self._done_at = 0.0
        self.used = parts.machine.monotonic()

    def _changed(self) -> None:
        with self._cond:
            self.version += 1
            self._cond.notify_all()

    def snapshot(self) -> dict[str, object]:
        """What `wait` gives the window."""
        with self._cond:
            capture = self._capture if self.phase == "recording" else None
            return {
                "version": self.version,
                "run": self.run,
                "phase": self.phase,
                "text": self.text,
                "error": self.error,
                "seconds": round(capture.seconds if capture is not None else self.seconds, 1),
                "latency_ms": self.latency_ms,
                "max_seconds": MAX_SECONDS,
            }

    # --- the key --------------------------------------------------------------------------------------

    def warm(self) -> None:
        """Fetch the key in the background, unless it is here or on its way."""
        with self._cond:
            if self._key or self._fetching:
                return
            self._fetching, self._key_error = True, ""
        threading.Thread(target=self._fetch, name="voice-key", daemon=True).start()

    def _fetch(self) -> None:
        key, why = "", ""
        try:
            key = self.p.read_key()
        except VoiceError as exc:
            why = str(exc)
        with self._cond:
            self._key, self._key_error, self._fetching = key, why, False
            self._cond.notify_all()

    def key(self) -> str:
        """The key, waiting for it if it is being fetched; VoiceError when there is none."""
        self.warm()
        with self._cond:
            self._cond.wait_for(lambda: not self._fetching, KEY_WAIT)
            if self._key:
                return self._key
            raise VoiceError(self._key_error or "the voice key took too long to fetch")

    def forget_key(self) -> None:
        """Drop the key, so the next use fetches it again (it was refused, or the helper ends)."""
        with self._cond:
            self._key = ""

    # --- recording ------------------------------------------------------------------------------------

    def start(self) -> dict[str, object]:
        """Record from now on; a recording already going on is kept."""
        with self._cond:
            if self.phase == "recording":
                return self.snapshot()
        self.cancel()
        self.p.hush()
        self.warm()
        with self._cond:
            run = self.run + 1
        capture = self.p.capture(self._changed)
        with self._cond:
            self.run, self.phase, self._capture = run, "recording", capture
            self.text, self.error, self.seconds, self.latency_ms = "", "", 0.0, 0
        threading.Thread(target=self._stream, args=(run, capture), name="voice-stream", daemon=True).start()
        self._changed()
        return self.snapshot()

    def stop(self) -> dict[str, object]:
        """End the recording; its words keep coming in until `done`."""
        with self._cond:
            capture = self._capture if self.phase == "recording" else None
            if capture is not None:
                self.phase, self._stopped_at = "transcribing", self.p.machine.monotonic()
        if capture is not None:
            threading.Thread(target=capture.stop, name="voice-stop", daemon=True).start()
            self._changed()
        return self.snapshot()

    def cancel(self) -> dict[str, object]:
        """End it and forget it all: sound, words, the session."""
        with self._cond:
            capture, words = self._capture, self._words
            self.run += 1
            self._capture = self._words = None
            self.phase, self.text, self.error = "idle", "", ""
        if words is not None:
            words.close()
        if capture is not None:
            capture.discard()
        self._changed()
        return self.snapshot()

    def _current(self, run: int) -> bool:
        with self._cond:
            return self.run == run

    def _heard(self, run: int) -> Callable[[], None]:
        def update() -> None:
            with self._cond:
                words = self._words
                if self.run != run or words is None:
                    return
            text = words.text()
            with self._cond:
                if self.run == run and self.phase in ("recording", "transcribing"):
                    self.text = text
            self._changed()

        return update

    def _open(self, run: int) -> Words | None:
        """The realtime session, or None (the whole recording is transcribed at the end instead).

        No key, or a refused one, ends the recording at once: nothing could transcribe it.
        """
        secret = self.key()
        try:
            words = self.p.session(secret, self._heard(run))
        except KeyRefusedError:
            raise
        except VoiceError:
            return None
        with self._cond:
            if self.run != run:
                words.close()
                return None
            self._words = words
        return words

    def _send(self, words: Words | None, capture: recorder.Capture, sent: int) -> int:
        if words is None or words.error:
            return sent
        data = capture.take(sent)
        try:
            words.append(data)
        except OSError:
            words.error = "the realtime connection broke"
        return sent + len(data)

    def _stream(self, run: int, capture: recorder.Capture) -> None:
        words: Words | None = None
        try:
            words = self._open(run)
            sent = 0
            while not capture.ended.is_set() and self._current(run):
                sent = self._send(words, capture, sent)
                if capture.seconds >= MAX_SECONDS:
                    self.stop()
                self.p.machine.sleep(SEND_EVERY)
            if not self._current(run):
                return
            self._send(words, capture, sent)
            self._finish(run, self._text(words, capture), capture.seconds, "")
        except VoiceError as exc:
            if isinstance(exc, KeyRefusedError):
                self.forget_key()
            self._finish(run, "", capture.seconds, str(exc))
        finally:
            if words is not None:
                words.close()
            capture.discard()

    def _text(self, words: Words | None, capture: recorder.Capture) -> str:
        if capture.why:
            raise VoiceError(capture.why)
        if capture.seconds < recorder.MIN_SECONDS:
            raise VoiceError("too short to send: press the microphone, speak, then press it again")
        text = ""
        if words is not None and not words.error:
            try:
                text = words.finish(FINISH_WAIT)
            except VoiceError:
                text = ""  # the whole recording, at once, below
        if not text:
            text = self.p.transcribe(recorder.wav(capture.take(0)), self.key()).strip()
        if not text:
            raise VoiceError("nothing was heard: try again, closer to the microphone")
        return text

    def _finish(self, run: int, text: str, seconds: float, error: str) -> None:
        now = self.p.machine.monotonic()
        with self._cond:
            if self.run != run:
                return
            self.phase = "error" if error else "done"
            self.text, self.error, self.seconds = text, error, seconds
            self.latency_ms = round((now - self._stopped_at) * 1000) if self._stopped_at else 0
            self._done_at, self._capture, self._words = now, None, None
        self._changed()

    # --- the window's other calls ---------------------------------------------------------------------

    def wait(self, after: int, timeout: float) -> dict[str, object]:
        """The state once its version passes `after`, or after `timeout` (WAIT_MAX at most)."""
        with self._cond:
            self._cond.wait_for(lambda: self.version > after, min(max(timeout, 0.0), WAIT_MAX))
        return self.snapshot()

    def speak(self, text: str) -> dict[str, object]:
        """Read `text` aloud here, unless the owner is recording."""
        with self._cond:
            if self.phase == "recording":
                return {"spoken": False, "reason": "recording"}
        try:
            audio = self.p.speech(text, self.key())
        except KeyRefusedError:
            self.forget_key()
            raise
        return {"spoken": True, "whole": self.p.play(audio)}

    def tidy(self) -> bool:
        """Forget a finished text nobody took; True once the helper has been unused for IDLE."""
        now = self.p.machine.monotonic()
        with self._cond:
            if self.phase in ("done", "error") and now - self._done_at > FORGET:
                self.phase, self.text, self.error = "idle", "", ""
                self.version += 1
                self._cond.notify_all()
            return self.phase == "idle" and now - self.used > IDLE
