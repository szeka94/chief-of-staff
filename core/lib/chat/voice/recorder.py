"""Recording: the first recorder that opens a microphone sends 24 kHz mono PCM down a pipe, kept in memory.

A recorder starts only when the owner presses (`Capture`), and nothing is written to disk: the
helper holds the sound until it is transcribed or discarded. A recorder that ends without a sound
could not open a microphone, and the next is tried while the window already shows the recording.
"""

from __future__ import annotations

import io
import os
import shutil
import signal
import subprocess
import threading
import wave
from collections.abc import Callable, Sequence

from chat.voice import VoiceError

RATE = 24000  # what OpenAI's realtime transcription takes
WIDTH = 2  # bytes a sample: signed 16-bit
CHUNK = 4800  # 100 ms
MIN_SECONDS = 0.3  # shorter is a slip of the finger: nothing is sent
STOP_WAIT = 2.0  # seconds a recorder gets to hand over what it has
_RIFF, _DATA = b"RIFF", b"data"
_HEADER_MAX = 4096

Spawn = Callable[[Sequence[str]], "subprocess.Popen[bytes]"]  # `piped`, or a test's stand-in

RECORDERS: tuple[tuple[str, list[str]], ...] = (
    ("parecord", ["parecord", "--raw", f"--rate={RATE}", "--channels=1", "--format=s16le", "--latency-msec=50"]),
    ("arecord", ["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(RATE), "-c", "1"]),
    (
        "ffmpeg",
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "pulse",
            "-i",
            "default",
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-f",
            "s16le",
            "-",
        ],
    ),
    ("pw-record", ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16", "-"]),  # writes a WAV
)
NONE_INSTALLED = (
    "no recorder is installed: install pulseaudio-utils (parecord), alsa-utils (arecord), ffmpeg "
    "or pipewire (pw-record)"
)


def piped(argv: Sequence[str]) -> subprocess.Popen[bytes]:
    """A recorder whose sound comes on its stdout; it ends with the helper (a broken pipe)."""
    return subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def wav(pcm: bytes) -> bytes:
    """A Capture's sound as a WAV, in memory."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(WIDTH)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return out.getvalue()


def after_header(head: bytes) -> bytes | None:
    """The sound after a WAV header, if there is one.

    The bytes as they are when there is none, or None while a header has begun but not ended.
    """
    if not head.startswith(_RIFF):
        return head
    at = head.find(_DATA, 12)
    if at < 0 or len(head) < at + 8:
        return None if len(head) < _HEADER_MAX else b""
    return head[at + 8 :]


def _last_line(data: bytes) -> str:
    lines = [line.strip() for line in data.decode("utf-8", "replace").splitlines() if line.strip()]
    return lines[-1][:160] if lines else ""


class Capture:
    """One recording, from the press until `stop` or `discard`; `pcm` is all of it so far."""

    def __init__(
        self,
        on_change: Callable[[], None],
        which: Callable[[str], str | None] = shutil.which,
        spawn: Spawn = piped,
    ) -> None:
        self.recorders = [(name, argv) for name, argv in RECORDERS if which(name)]
        if not self.recorders:
            raise VoiceError(NONE_INSTALLED)
        self.pcm = bytearray()
        self.name = ""
        self.why = ""  # set when no recorder could record
        self.ended = threading.Event()
        self._on_change, self._spawn = on_change, spawn
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._stopping = False
        threading.Thread(target=self._run, name="voice-recorder", daemon=True).start()

    @property
    def seconds(self) -> float:
        """How much sound has come in."""
        return len(self.pcm) / (RATE * WIDTH)

    def take(self, start: int) -> bytes:
        """The sound from byte `start` on."""
        with self._lock:
            return bytes(self.pcm[start:])

    def _run(self) -> None:
        tried: list[str] = []
        try:
            for name, argv in self.recorders:
                complaint = self._record(name, argv)
                if self.pcm or self._stopping:
                    return
                tried.append(f"{name}: {complaint}")
            self.why = "no microphone could be opened (" + "; ".join(tried) + ")"
        finally:
            self.ended.set()
            self._on_change()

    def _record(self, name: str, argv: list[str]) -> str:
        with self._lock:
            if self._stopping:
                return "stopped"
            proc = self._proc = self._spawn(argv)
            self.name = name
        head: bytes | None = b""  # None once a header, if any, is behind
        while proc.stdout is not None:
            got = os.read(proc.stdout.fileno(), CHUNK)
            if not got:
                break
            if head is not None:
                sound = after_header(head + got)
                if sound is None:
                    head += got
                    continue
                head, got = None, sound
            with self._lock:
                self.pcm += got
            self._on_change()
        err = proc.stderr.read() if proc.stderr is not None else b""
        return _last_line(err) or f"exit {proc.wait()}"

    def _end(self, sig: int) -> None:
        with self._lock:
            self._stopping = True
            proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.send_signal(sig)
            try:
                proc.wait(STOP_WAIT)
            except subprocess.TimeoutExpired:
                proc.kill()
        self.ended.wait(STOP_WAIT)

    def stop(self) -> None:
        """End the recording, keeping what the recorder had; returns once it has handed it over."""
        self._end(signal.SIGINT)

    def discard(self) -> None:
        """End it and forget every sound."""
        self._end(signal.SIGKILL)
        with self._lock:
            self.pcm = bytearray()
