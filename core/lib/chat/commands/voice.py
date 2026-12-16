"""Voice for the chat window's composer (core/lib/chat/voice/): record, transcribe, read aloud.

    voice start --json           {"recording", "already", "recorder", "max_seconds"}
    voice stop --json            {"text", "seconds", "latency_ms", "send"}: the recording, as text
    voice cancel --json          {"cancelled"}: the recording deleted, nothing sent
    voice speak --text=T --json  {"spoken", "whole"}, or {"spoken": false, "reason"}
    voice hush --json            {"stopped"}
    voice reap --folder=F        the backstop `start` runs beside each recording

Off unless manager.toml has [chat] enabled = true and voice = true; cancel, hush and reap work
always, so the window can always stop what it started. Recording happens only when the window asks.
"""

from __future__ import annotations

import sys
from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from chat import fail, reply, settings
from chat.voice import SPEAK_MAX, VoiceError, clock, key, openai_api, procs, recorder, speaker

NAME = "voice"
HELP = "record the owner and transcribe it, or read a short reply aloud ([chat] voice = true)"
CHAT = Path(__file__).resolve().parents[3] / "bin" / "chat.py"
OFF = "voice is off: set [chat] voice = true (and enabled = true) in manager.toml"


@dataclass(frozen=True)
class Call:
    """One `voice` call: its arguments, the home, the machine and the home's voice settings."""

    args: Namespace
    home: Path
    machine: clock.Machine
    conf: settings.Voice

    def key(self) -> str:
        """The voice key, read now."""
        return key.read(self.home, self.conf.key_path, self.conf.key_fallback)


def _start(call: Call) -> tuple[dict[str, object], str]:
    def reaper(folder: Path) -> list[str]:
        return [sys.executable, "-I", str(CHAT), "--home", str(call.home), "voice", "reap", f"--folder={folder}"]

    out = recorder.start(call.machine, check_key=call.key, reaper=reaper)
    return out, f"recording with {out['recorder']}: `voice stop` ends it"


def _stop(call: Call) -> tuple[dict[str, object], str]:
    began = call.machine.monotonic()
    audio, seconds = recorder.collect(call.machine)
    text = openai_api.transcribe(audio, call.key())
    if not text:
        raise VoiceError("nothing was heard: try again, closer to the microphone")
    ms = round((call.machine.monotonic() - began) * 1000)
    return {"text": text, "seconds": round(seconds, 1), "latency_ms": ms, "send": call.conf.send}, text


def _cancel(call: Call) -> tuple[dict[str, object], str]:
    gone = recorder.cancel(call.machine)
    return {"cancelled": gone}, "recording deleted" if gone else "nothing was being recorded"


def _speak(call: Call) -> tuple[dict[str, object], str]:
    said = speaker.speakable(call.args.text)
    why = "nothing to read aloud" if not said else "too long to read aloud" if len(said) > SPEAK_MAX else ""
    if why:
        return {"spoken": False, "reason": why}, why
    whole = speaker.play(openai_api.speech(said, call.key()), call.machine)
    return {"spoken": True, "whole": whole}, "read aloud" if whole else "stopped"


def _hush(call: Call) -> tuple[dict[str, object], str]:
    n = speaker.hush(call.machine)
    return {"stopped": n}, f"stopped {n}"


def _reap(call: Call) -> tuple[dict[str, object], str]:
    folder = Path(call.args.folder)
    if folder.parent != procs.private(call.machine) or not folder.name.startswith("rec-"):
        raise VoiceError(f"{folder} is not a recording's folder")
    recorder.reap(folder, call.machine)
    return {"reaped": True}, "done"


ACTIONS: dict[str, Callable[[Call], tuple[dict[str, object], str]]] = {
    "start": _start,
    "stop": _stop,
    "cancel": _cancel,
    "speak": _speak,
    "hush": _hush,
    "reap": _reap,
}
ALWAYS = ("cancel", "hush", "reap")


def arguments(parser: ArgumentParser) -> None:
    """The action, the text to read aloud, the reaper's folder and the output format."""
    parser.add_argument("action", choices=list(ACTIONS))
    parser.add_argument("--text", default="", help="speak: what to read aloud; give it as --text=TEXT")
    parser.add_argument("--folder", default="", help="reap: the recording's folder (start passes it)")
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """Do the action; a failure is {"error"} in plain words, and a recording is deleted with it."""
    machine = clock.system()
    call = Call(args, home, machine, settings.voice(home))
    if not call.conf.enabled and args.action not in ALWAYS:
        recorder.cancel(machine)
        return fail(args, OFF)
    try:
        record, text = ACTIONS[args.action](call)
    except VoiceError as exc:
        if args.action in ("start", "stop"):
            recorder.cancel(machine)
        return fail(args, str(exc))
    reply(args, record, text)
    return 0
