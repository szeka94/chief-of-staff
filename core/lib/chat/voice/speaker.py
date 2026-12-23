"""Reading a reply aloud: its words as they sound, played here until they end or are hushed."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from chat.voice import VoiceError, procs
from chat.voice.clock import Machine

AUDIO = "speech.wav"
PLAY_MAX = 55  # seconds a reply plays at most (the window's call times out at 60)
HUSH_WAIT = 0.5

PLAYERS: tuple[tuple[str, Callable[[str], list[str]]], ...] = (
    ("paplay", lambda f: ["paplay", f]),
    ("pw-play", lambda f: ["pw-play", f]),
    ("aplay", lambda f: ["aplay", "-q", f]),
    ("mpv", lambda f: ["mpv", "--no-video", "--really-quiet", f]),
    ("ffplay", lambda f: ["ffplay", "-nodisp", "-autoexit", "-loglevel", "error", f]),
)
_SPOKEN = (
    (re.compile(r"```.*?(```|$)", re.DOTALL), " (code) "),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"!?\[([^\]]{0,500})\]\([^)]{0,2000}\)"), r"\1"),
    (re.compile(r"https?://\S+"), "a link"),
    (re.compile(r"^\s{0,3}(#{1,6}|>|[-*+]|\d+[.)])\s+", re.MULTILINE), ""),
    (re.compile(r"[*_~|]+"), ""),
    (re.compile(r"\s+"), " "),
)


def speakable(markdown: str) -> str:
    """A reply as it sounds: code and links' targets left out, markup gone, one line."""
    text = markdown
    for pattern, replacement in _SPOKEN:
        text = pattern.sub(replacement, text)
    return text.strip()


def hush(machine: Machine) -> int:
    """Stop every reply being played; how many were."""
    stopped = 0
    for folder in procs.folders(procs.private(machine), "say"):
        pid = procs.state(folder).get("pid")
        if procs.alive(pid, str(folder)):
            procs.end(pid, str(folder), machine, wait=HUSH_WAIT)
            stopped += 1
        procs.discard(folder)
    return stopped


def play(
    audio: bytes,
    machine: Machine,
    *,
    which: Callable[[str], str | None] = shutil.which,
    spawn: Callable[..., subprocess.Popen[bytes]] = procs.detached,
) -> bool:
    """Play a WAV until it ends, is hushed, or PLAY_MAX; False when it was stopped early. Deleted after."""
    player = next(((name, argv) for name, argv in PLAYERS if which(name)), None)
    if player is None:
        raise VoiceError(
            "no audio player is installed: install pulseaudio-utils (paplay), pipewire (pw-play), "
            "alsa-utils (aplay) or mpv"
        )
    hush(machine)
    folder = Path(tempfile.mkdtemp(prefix="say-", dir=procs.private(machine)))
    try:
        (folder / AUDIO).write_bytes(audio)
        proc = spawn(player[1](str(folder / AUDIO)))
        procs.write_state(folder, {"pid": proc.pid, "player": player[0]})
        stop_at = machine.monotonic() + PLAY_MAX
        while proc.poll() is None and machine.monotonic() < stop_at and folder.exists():
            machine.sleep(0.1)
        if proc.poll() is None:
            procs.end(proc.pid, str(folder), machine, wait=HUSH_WAIT)
        return proc.wait() == 0 and folder.exists()
    finally:
        procs.discard(folder)
