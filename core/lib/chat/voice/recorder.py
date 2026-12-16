"""Recording: the first recorder that opens a microphone writes 16 kHz mono WAV until it is ended.

The recorder outlives the `voice start` call that began it. `collect` ends it and takes the audio,
deleting its folder before anything is sent; `cancel` deletes it unsent. The reaper (`reap`, started
with each recording through `chat.py voice reap`) ends a recording nobody ended at MAX_SECONDS and
deletes it GRACE later; `sweep` deletes what a crash left.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
import wave
from collections.abc import Callable, Sequence
from pathlib import Path

from chat.voice import GRACE, MAX_SECONDS, VoiceError, procs, speaker
from chat.voice.clock import Machine

RATE = 16000
AUDIO = "audio.wav"
LOG = "recorder.log"  # the recorder's own complaints (no audio, no words): why it couldn't open
OPEN_WAIT = 0.4  # a recorder that dies this soon could not open a microphone
MIN_SECONDS = 0.3  # shorter is a slip of the finger: nothing is sent
STATELESS_MAX = 60  # a folder with no state this old is a start that died half-way
WAV_HEADER = 44

Spawn = Callable[..., "subprocess.Popen[bytes]"]  # procs.detached, or a test's stand-in

RECORDERS: tuple[tuple[str, Callable[[str], list[str]]], ...] = (
    ("pw-record", lambda f: ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16", f]),
    ("parecord", lambda f: ["parecord", f"--rate={RATE}", "--channels=1", "--format=s16le", "--file-format=wav", f]),
    ("arecord", lambda f: ["arecord", "-q", "-f", "S16_LE", "-r", str(RATE), "-c", "1", "-t", "wav", f]),
    (
        "ffmpeg",
        lambda f: [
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
            "-y",
            f,
        ],
    ),
)


def current(root: Path) -> Path | None:
    """The recording's folder, if there is one."""
    found = procs.folders(root, "rec")
    return found[-1] if found else None


def _started(folder: Path) -> float | None:
    value = procs.state(folder).get("started")
    return float(value) if isinstance(value, (int, float)) else None


def sweep(root: Path, machine: Machine) -> None:
    """Delete what a crash left: recordings past MAX_SECONDS + GRACE, and starts that never finished."""
    now = machine.now()
    for folder in procs.folders(root, "rec"):
        started = _started(folder)
        if started is None:
            try:
                stale = now - folder.stat().st_mtime > STATELESS_MAX
            except OSError:
                continue
        else:
            stale = now - started > MAX_SECONDS + GRACE
        if stale:
            procs.end(procs.state(folder).get("pid"), str(folder), machine)
            procs.discard(folder)


def _last_line(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1][:160] if lines else ""


def _open(folder: Path, machine: Machine, which: Callable[[str], str | None], spawn: Spawn) -> str:
    """Start the first recorder that keeps running; one that dies at once had no microphone."""
    audio = folder / AUDIO
    tried: list[str] = []
    for name, argv in RECORDERS:
        if not which(name):
            continue
        proc = spawn(argv(str(audio)), folder / LOG)
        machine.sleep(OPEN_WAIT)
        if proc.poll() is None:
            procs.write_state(folder, {"pid": proc.pid, "recorder": name, "started": machine.now()})
            return name
        tried.append(f"{name}: {_last_line(folder / LOG) or f'exit {proc.returncode}'}")
        audio.unlink(missing_ok=True)
    if not tried:
        raise VoiceError(
            "no recorder is installed: install pipewire (pw-record), pulseaudio-utils (parecord), "
            "alsa-utils (arecord) or ffmpeg"
        )
    raise VoiceError("no microphone could be opened (" + "; ".join(tried) + ")")


def start(
    machine: Machine,
    *,
    check_key: Callable[[], object] | None = None,
    reaper: Callable[[Path], Sequence[str]] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    spawn: Spawn = procs.detached,
) -> dict[str, object]:
    """Start recording, and stop any reply being read.

    `check_key` runs once it records, so a missing key stops it at once. A recording already
    running is kept (`already`).
    """
    root = procs.private(machine)
    sweep(root, machine)
    speaker.hush(machine)
    old = current(root)
    if old is not None:
        st = procs.state(old)
        if procs.alive(st.get("pid"), str(old)):
            return {"recording": True, "already": True, "recorder": st.get("recorder", ""), "max_seconds": MAX_SECONDS}
        procs.discard(old)  # an earlier one, stopped at its limit and never collected
    folder = Path(tempfile.mkdtemp(prefix="rec-", dir=root))
    try:
        name = _open(folder, machine, which, spawn)
        if reaper is not None:
            spawn(reaper(folder))
        if check_key is not None:
            check_key()
    except BaseException:
        procs.end(procs.state(folder).get("pid"), str(folder), machine)
        procs.discard(folder)
        raise
    return {"recording": True, "already": False, "recorder": name, "max_seconds": MAX_SECONDS}


def duration(data: bytes) -> float:
    """A WAV's seconds, from its header; from its size when the header wasn't finished."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            frames, rate = w.getnframes(), w.getframerate()
    except (wave.Error, EOFError):
        frames, rate = 0, 0
    if frames and rate:
        return float(frames) / float(rate)
    return max(0, len(data) - WAV_HEADER) / (RATE * 2)


def collect(machine: Machine) -> tuple[bytes, float]:
    """End the recording and take its audio: (the WAV's bytes, its seconds). Its folder is gone after."""
    folder = current(procs.private(machine))
    if folder is None:
        raise VoiceError("nothing is being recorded")
    try:
        procs.end(procs.state(folder).get("pid"), str(folder), machine)
        data = (folder / AUDIO).read_bytes()
    except FileNotFoundError:
        raise VoiceError("the recorder wrote nothing: is a microphone connected?") from None
    finally:
        procs.discard(folder)
    seconds = duration(data)
    if seconds < MIN_SECONDS:
        raise VoiceError("too short to send: press the microphone, speak, then press it again")
    return data, seconds


def cancel(machine: Machine) -> bool:
    """End the recording and delete it, sending nothing; False when there was none."""
    folder = current(procs.private(machine))
    if folder is None:
        return False
    procs.end(procs.state(folder).get("pid"), str(folder), machine)
    procs.discard(folder)
    return True


def reap(folder: Path, machine: Machine) -> None:
    """The backstop started with each recording: end it at MAX_SECONDS, delete it GRACE later."""
    started = _started(folder)
    if started is None:
        started = machine.now()
    while folder.exists() and machine.now() < started + MAX_SECONDS:
        machine.sleep(1)
    if not folder.exists():
        return
    procs.end(procs.state(folder).get("pid"), str(folder), machine)
    while folder.exists() and machine.now() < started + MAX_SECONDS + GRACE:
        machine.sleep(1)
    procs.discard(folder)
