"""Voice for the chat window's composer (core/lib/chat/voice/): record, transcribe, read aloud.

    voice serve --json           {"ready"}: the helper running and fetching the key (the window
                                 calls it when it connects, so a press records at once)
    voice start --json           the state, recording from now on
    voice stop --json            the state: the recording ended, its last words coming in
    voice wait --after=N --json  the state once it changes past version N (or a few seconds):
                                 {version, run, phase, text, error, seconds, latency_ms, max_seconds,
                                 send}; phase is idle, recording, transcribing, done or error
    voice cancel --json          {"cancelled"}: the recording and its words dropped
    voice speak --text=T --json  {"spoken", "whole"}, or {"spoken": false, "reason"}
    voice hush --json            {"stopped"}
    voice helper                 the helper itself, which `serve` and `start` run when it is missing

Off unless manager.toml has [chat] enabled = true and voice = true; then every call but cancel and
hush ends the helper, and the key with it. Recording happens only between start and stop.
"""

from __future__ import annotations

import sys
from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from chat import fail, reply, settings
from chat.voice import SPEAK_MAX, VoiceError, clock, helper, key, openai_api, realtime, recorder, server, speaker

NAME = "voice"
HELP = "record the owner and transcribe it, or read a short reply aloud ([chat] voice = true)"
CHAT = Path(__file__).resolve().parents[3] / "bin" / "chat.py"
OFF = "voice is off: set [chat] voice = true (and enabled = true) in manager.toml"
WAIT = 6.0  # seconds a `wait` is held when nothing changes


@dataclass(frozen=True)
class Call:
    """One `voice` call: its arguments, the home, the machine and the home's voice settings."""

    args: Namespace
    home: Path
    machine: clock.Machine
    conf: settings.Voice

    def path(self) -> Path:
        """The helper's socket."""
        return server.socket_path(self.machine, self.home)

    def ask(self, request: dict[str, object]) -> dict[str, object]:
        """Ask the helper, starting it when it isn't running."""
        argv = [sys.executable, "-I", str(CHAT), "--home", str(self.home), "voice", "helper"]
        return server.reach(self.path(), request, self.machine, lambda: server.launch(argv))

    def tell(self, request: dict[str, object]) -> dict[str, object] | None:
        """Ask the helper if it is running; None when it isn't."""
        try:
            return server.call(self.path(), request)
        except OSError:
            return None


def _parts(call: Call) -> helper.Parts:
    machine, home = call.machine, call.home

    def read_key() -> str:
        conf = settings.voice(home)  # read when the key is: a changed setting applies
        return key.read(home, conf.key_path, conf.key_fallback)

    return helper.Parts(
        machine=machine,
        read_key=read_key,
        capture=recorder.Capture,
        session=realtime.Session,
        transcribe=openai_api.transcribe,
        speech=openai_api.speech,
        play=lambda audio: speaker.play(audio, machine),
        hush=lambda: speaker.hush(machine),
    )


def _helper(call: Call) -> tuple[dict[str, object], str]:
    server.serve(helper.Helper(_parts(call)), call.path())
    return {"served": True}, "the helper ended"


def _state(out: dict[str, object], call: Call) -> tuple[dict[str, object], str]:
    out["send"] = call.conf.send
    return out, f"{out.get('phase')}: {out.get('error') or 'ok'}"


def _speak(call: Call) -> tuple[dict[str, object], str]:
    said = speaker.speakable(call.args.text)
    why = "nothing to read aloud" if not said else "too long to read aloud" if len(said) > SPEAK_MAX else ""
    if why:
        return {"spoken": False, "reason": why}, why
    out = call.ask({"do": "speak", "text": said})
    return out, "read aloud" if out.get("whole") else str(out.get("reason") or "stopped")


ACTIONS: dict[str, Callable[[Call], tuple[dict[str, object], str]]] = {
    "serve": lambda c: (c.ask({"do": "ping"}), "the helper is running"),
    "start": lambda c: _state(c.ask({"do": "start"}), c),
    "stop": lambda c: _state(c.ask({"do": "stop"}), c),
    "wait": lambda c: _state(c.ask({"do": "wait", "after": c.args.after, "timeout": WAIT}), c),
    "cancel": lambda c: ({"cancelled": c.tell({"do": "cancel"}) is not None}, "dropped"),
    "speak": _speak,
    "hush": lambda c: (c.tell({"do": "hush"}) or {"stopped": 0}, "hushed"),
    "helper": _helper,
}
ALWAYS = ("cancel", "hush")


def arguments(parser: ArgumentParser) -> None:
    """The action, its values and the output format."""
    parser.add_argument("action", choices=list(ACTIONS))
    parser.add_argument("--text", default="", help="speak: what to read aloud; give it as --text=TEXT")
    parser.add_argument("--after", type=int, default=-1, help="wait: the version the window has seen")
    parser.add_argument("--json", action="store_true", help="print a JSON record")


def run(args: Namespace, home: Path) -> int:
    """Do the action; a failure is {"error"} in plain words."""
    machine = clock.system()
    call = Call(args, home.absolute(), machine, settings.voice(home))
    if not call.conf.enabled and args.action not in ALWAYS:
        call.tell({"do": "quit"})
        return fail(args, OFF)
    try:
        record, text = ACTIONS[args.action](call)
    except VoiceError as exc:
        return fail(args, str(exc))
    reply(args, record, text)
    return 0
