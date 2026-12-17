"""`chat.py voice`: the helper records, transcribes and reads aloud. Recorders and players are stand-ins
on a PATH of their own (no microphone or speaker is touched), OpenAI is a stand-in realtime session
and a stand-in HTTPS connection (no call leaves), and the key comes from a stand-in secrets manager.
The helper runs in a thread of the test, behind its real socket. What is checked above all: nothing
is recorded before a press, no sound is written to disk, and the key is never printed."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from argparse import Namespace
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import ClassVar
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import secret
from chat import settings
from chat.commands import voice as voice_command
from chat.voice import KEY, VoiceError, clock, helper, openai_api, procs, realtime, recorder, server, speaker

ROOT = Path(__file__).resolve().parents[2]
_spec = spec_from_file_location("chat_cli_voice", ROOT / "core" / "bin" / "chat.py")
assert _spec is not None
assert _spec.loader is not None
chat_cli = module_from_spec(_spec)
_spec.loader.exec_module(chat_cli)

KEY_VALUE = "sk-test-0123456789abcdef"
ON = "[chat]\nenabled = true\nvoice = true\n"
HEARD = "Szia, ez egy teszt. And some English."
SO_FAR = "Szia, ez egy"

# A microphone: a second of sound at once (after `HEAD`), then more, until SIGINT. It notes that it
# was started, in the folder it is in.
RECORDER = f"""#!{sys.executable}
import os, signal, sys, time
open(os.path.join(os.path.dirname(sys.argv[0]), "started"), "a").write(os.path.basename(sys.argv[0]) + "\\n")
stop = []
signal.signal(signal.SIGINT, lambda *a: stop.append(1))
os.write(1, HEAD + b"\\1\\0" * FIRST)
while not stop:
    os.write(1, b"\\1\\0" * 2400)
    time.sleep(0.05)
"""


def mic(head: bytes = b"", first: int = 24000) -> str:
    return RECORDER.replace("HEAD", repr(head)).replace("FIRST", str(first))


# pw-record writes a WAV header first.
WAV_HEAD = b"RIFF\0\0\0\0WAVEfmt \x10\0\0\0" + b"\0" * 16 + b"data\0\0\0\0"
# No microphone: it says so and exits.
NO_MIC = f"""#!{sys.executable}
import sys
sys.stderr.write("stream error: no source available\\n")
sys.exit(1)
"""
# A player that plays for as many seconds as its file says, or until stopped.
PLAYER = f"""#!{sys.executable}
import sys, time
time.sleep(float(open(sys.argv[-1]).read().split()[0] or 0))
"""


class Words:
    """A stand-in realtime session: words come as sound does; `finish` gives the whole text."""

    made: ClassVar[list[Words]] = []
    refuse: ClassVar[VoiceError | None] = None
    breaks = False

    def __init__(self, key: str, on_change, opener=None) -> None:
        if Words.refuse is not None:
            raise Words.refuse
        self.key, self.on_change, self.error, self.closed = key, on_change, "", False
        self.sound = bytearray()
        Words.made.append(self)

    def append(self, pcm: bytes) -> None:
        if pcm:
            self.sound += pcm
            self.on_change()

    def text(self) -> str:
        return SO_FAR if self.sound else ""

    def finish(self, timeout: float) -> str:
        if Words.breaks:
            raise VoiceError("OpenAI's realtime API closed: going away")
        return HEARD

    def close(self) -> None:
        self.closed = True


class Connection:
    """A stand-in for http.client.HTTPSConnection (the whole-recording transcription, and speech)."""

    asked: ClassVar[list] = []
    answers: ClassVar[list] = []

    def __init__(self, host, timeout=None):
        self.host, self.answer = host, None

    def request(self, method, path, body=None, headers=None):
        Connection.asked.append({"host": self.host, "path": path, "body": body, "headers": headers})
        self.answer = Connection.answers.pop(0) if Connection.answers else {"text": HEARD}
        if isinstance(self.answer, BaseException):
            raise self.answer

    def getresponse(self):
        status, body = self.answer if isinstance(self.answer, tuple) else (200, self.answer)
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return mock.Mock(status=status, read=lambda: raw)

    def close(self):
        pass


class Voice(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home, self.bin, run_dir = root / "home", root / "bin", root / "run"
        for d in (self.home, self.bin, run_dir):
            d.mkdir()
        (self.home / "manager.toml").write_text(ON, encoding="utf-8")
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(run_dir), "PATH": str(self.bin)})
        env.start()
        self.addCleanup(env.stop)
        self.machine = clock.system()
        self.base = procs.private(self.machine)
        self.secrets = {("/", KEY): KEY_VALUE}
        for patcher in (
            mock.patch.object(secret, "get", side_effect=self.read_secret),
            mock.patch("http.client.HTTPSConnection", Connection),
            mock.patch.object(realtime, "Session", Words),
            mock.patch.object(server, "launch", lambda argv: self.launch()),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        Connection.asked, Connection.answers = [], []
        Words.made, Words.refuse, Words.breaks = [], None, False
        self.helpers: list[threading.Thread] = []
        self.addCleanup(self.end_helpers)

    # --- stand-ins ---

    def tool(self, name: str, script: str) -> None:
        path = self.bin / name
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)

    def read_secret(self, name: str, path: str = "/", env: object = None, home: object = None) -> str:
        if (path, name) not in self.secrets:
            raise secret.SecretError(f"infisical could not read {name} (exit 1): secret not found")
        return self.secrets[(path, name)]

    def launch(self) -> None:
        """What `chat.py voice helper` does, in a thread of this test."""
        call = voice_command.Call(Namespace(), self.home.absolute(), self.machine, settings.voice(self.home))
        h = helper.Helper(voice_command._parts(call))
        thread = threading.Thread(target=server.serve, args=(h, call.path()), daemon=True)
        thread.start()
        self.helpers.append(thread)

    def end_helpers(self) -> None:
        with contextlib.suppress(OSError, VoiceError):
            server.call(server.socket_path(self.machine, self.home.absolute()), {"do": "quit"}, timeout=2)
        for thread in self.helpers:
            thread.join(5)

    def cli(self, *args: str) -> tuple[int, dict]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = chat_cli.main(["--home", str(self.home), "voice", *args, "--json"])
        self.assertNotIn(KEY_VALUE, out.getvalue() + err.getvalue())
        return code, json.loads(out.getvalue())

    def until(self, *phases: str, after: int = -1, text: str | None = None) -> dict:
        """The helper's state once it is in one of `phases` (and has `text`, when given)."""
        for _ in range(60):
            code, out = self.cli("wait", f"--after={after}")
            self.assertEqual(code, 0, out)
            if out["phase"] in phases and (text is None or out["text"] == text):
                return out
            after = out["version"]
        raise AssertionError(f"never reached {phases}: {out}")

    def talk(self) -> dict:
        """Press, and wait until some sound has come in."""
        code, out = self.cli("start")
        self.assertEqual(code, 0, out)
        for _ in range(100):
            if out["phase"] != "recording" or out["seconds"] >= 0.5:
                return out
            time.sleep(0.02)
            out = self.cli("wait", f"--after={out['version']}")[1]
        raise AssertionError(f"no sound came in: {out}")

    def no_sound_on_disk(self) -> None:
        left = [p.name for p in self.base.iterdir() if not p.name.endswith(".sock")]
        self.assertEqual(left, [], "something was written beside the socket")

    def started(self) -> list[str]:
        path = self.bin / "started"
        return path.read_text().split() if path.exists() else []

    # --- recording and transcribing ---

    def test_serve_fetches_the_key_and_opens_no_microphone(self) -> None:
        self.tool("parecord", mic())
        self.assertEqual(self.cli("serve"), (0, {"ready": True}))
        for _ in range(100):
            if secret.get.call_count:
                break
            time.sleep(0.02)
        self.assertEqual(secret.get.call_count, 1)
        time.sleep(0.2)
        self.assertEqual(self.started(), [])  # nothing records until a press
        self.no_sound_on_disk()

    def test_words_come_while_recording_and_the_rest_after_the_stop(self) -> None:
        self.tool("parecord", mic())
        code, out = self.cli("start")
        self.assertEqual((code, out["phase"], out["max_seconds"]), (0, "recording", 180))
        self.until("recording", after=out["version"], text=SO_FAR)
        self.assertEqual(self.started(), ["parecord"])
        self.assertEqual(self.cli("stop")[1]["phase"], "transcribing")
        done = self.until("done", "error")
        self.assertEqual((done["phase"], done["text"], done["send"]), ("done", HEARD, False))
        self.assertGreater(done["seconds"], 0.9)
        (session,) = Words.made
        self.assertEqual(session.key, KEY_VALUE)
        self.assertTrue(session.closed)
        self.assertEqual(Connection.asked, [])  # all of it through the realtime session
        self.no_sound_on_disk()

    def test_send_at_once_is_the_owners_setting(self) -> None:
        self.tool("parecord", mic())
        (self.home / "manager.toml").write_text(ON + "voice_send = true\n", encoding="utf-8")
        self.talk()
        self.cli("stop")
        self.assertTrue(self.until("done")["send"])

    def test_a_recording_stops_itself_at_its_limit(self) -> None:
        self.tool("parecord", mic())  # a second of sound at once: past a limit of half a second
        with mock.patch.object(helper, "MAX_SECONDS", 0.5):
            code, out = self.cli("start")
            self.assertEqual((code, out["max_seconds"]), (0, 0.5))
            done = self.until("done", "error")  # nobody pressed stop
        self.assertEqual((done["phase"], done["text"]), ("done", HEARD))
        self.assertTrue(Words.made[0].closed)
        self.no_sound_on_disk()

    def test_a_broken_realtime_session_falls_back_to_the_whole_recording(self) -> None:
        self.tool("parecord", mic())
        for case in ("refused", "broke"):
            with self.subTest(case=case):
                Words.refuse = VoiceError("OpenAI's API can't be reached: timed out") if case == "refused" else None
                Words.breaks = case == "broke"
                Connection.asked = []
                self.talk()
                self.cli("stop")
                done = self.until("done", "error")
                self.assertEqual((done["phase"], done["text"]), ("done", HEARD))
                (asked,) = Connection.asked
                self.assertEqual(asked["path"], "/v1/audio/transcriptions")
                self.assertIn(b"RIFF", asked["body"])
                self.assertEqual(asked["headers"]["Authorization"], f"Bearer {KEY_VALUE}")
                self.no_sound_on_disk()

    def test_the_next_recorder_is_tried_and_a_wav_header_is_skipped(self) -> None:
        self.tool("parecord", NO_MIC)
        self.tool("pw-record", mic(head=WAV_HEAD))
        self.cli("start")
        self.until("recording", text=SO_FAR)
        self.cli("stop")
        self.assertEqual(self.until("done", "error")["phase"], "done")
        self.assertEqual(self.started(), ["pw-record"])
        self.assertEqual(bytes(Words.made[0].sound[:4]), b"\1\0\1\0")  # the sound, not the header

    def test_no_microphone_and_no_recorder_say_so(self) -> None:
        self.tool("parecord", NO_MIC)
        self.cli("start")
        out = self.until("error")
        self.assertIn("no microphone could be opened (parecord: stream error: no source available)", out["error"])
        (self.bin / "parecord").unlink()
        code, out = self.cli("start")
        self.assertEqual(code, 1)
        self.assertIn("no recorder is installed", out["error"])

    def test_a_second_start_while_recording_keeps_the_first(self) -> None:
        self.tool("parecord", mic())
        first = self.talk()
        second = self.cli("start")[1]
        self.assertEqual((second["run"], second["phase"]), (first["run"], "recording"))
        self.assertEqual(self.started(), ["parecord"])

    def test_too_short_or_nothing_heard_is_an_error_not_an_empty_message(self) -> None:
        self.tool("parecord", mic(first=10).replace("time.sleep(0.05)", "time.sleep(5)"))
        self.cli("start")
        self.cli("stop")
        self.assertIn("too short to send", self.until("error")["error"])
        self.tool("parecord", mic())
        Words.breaks = True
        Connection.answers.append({"text": "  "})
        self.talk()
        self.cli("stop")
        self.assertIn("nothing was heard", self.until("error")["error"])

    def test_cancel_drops_it_and_sends_nothing(self) -> None:
        self.tool("parecord", mic())
        self.assertEqual(self.cli("cancel")[1], {"cancelled": False})  # no helper: nothing to drop
        self.cli("start")
        self.assertEqual(self.cli("cancel")[1], {"cancelled": True})
        self.assertEqual(self.until("idle")["text"], "")
        self.assertTrue(Words.made[0].closed)
        self.assertEqual(Connection.asked, [])
        self.no_sound_on_disk()

    def test_off_ends_the_helper_and_the_key_with_it(self) -> None:
        self.tool("parecord", mic())
        self.cli("serve")
        for text in ("", "[chat]\nenabled = true\n", "[chat]\nvoice = true\n"):
            with self.subTest(text=text):
                (self.home / "manager.toml").write_text(text, encoding="utf-8")
                code, out = self.cli("start")
                self.assertEqual(code, 1)
                self.assertIn("voice is off", out["error"])
        self.helpers[0].join(5)
        self.assertFalse(self.helpers[0].is_alive())
        self.assertEqual(self.started(), [])
        self.assertEqual(list(self.base.iterdir()), [])

    def test_the_helper_answers_only_its_own_user(self) -> None:
        other = dataclasses.replace(self.machine, uid=os.getuid() + 1)  # a helper of another user
        call = voice_command.Call(Namespace(), self.home.absolute(), other, settings.voice(self.home))
        path = server.socket_path(self.machine, self.home.absolute())
        thread = threading.Thread(
            target=server.serve, args=(helper.Helper(voice_command._parts(call)), path), daemon=True
        )
        thread.start()  # not joined at the end: its quit would be refused too
        for _ in range(100):
            if path.exists():
                break
            time.sleep(0.02)
        with self.assertRaises((OSError, VoiceError)):  # closed without an answer
            server.call(path, {"do": "ping"}, timeout=2)
        path.unlink()

    def test_bad_settings_are_refused(self) -> None:
        for text, why in (
            ('[chat]\nenabled = true\nvoice = "yes"\n', "voice must be true or false"),
            (ON + 'voice_key_path = "llm"\n', "must start with /"),
            (ON + 'voice_key_fallback = "OPENAI"\n', "must be /folder/NAME"),
        ):
            with self.subTest(text=text):
                (self.home / "manager.toml").write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, why):
                    settings.voice(self.home)

    def test_no_key_names_the_key_and_sends_nothing(self) -> None:
        self.tool("parecord", mic())
        self.secrets.clear()
        self.cli("start")
        self.assertIn("no voice key: create COS_VOICE_OPENAI_API_KEY", self.until("error")["error"])
        self.assertEqual(Words.made, [])
        self.no_sound_on_disk()

    def test_the_key_folder_and_the_fallback_are_settings(self) -> None:
        self.tool("parecord", mic())
        self.secrets = {("/shop", "PERSONAL_OPENAI"): KEY_VALUE}
        (self.home / "manager.toml").write_text(
            ON + 'voice_key_path = "/voice"\nvoice_key_fallback = "/shop/PERSONAL_OPENAI"\n', encoding="utf-8"
        )
        self.talk()
        self.cli("stop")
        self.assertEqual(self.until("done", "error")["phase"], "done")
        tried = [(c.args[0], c.kwargs["path"]) for c in secret.get.call_args_list]
        self.assertEqual(tried[:2], [(KEY, "/voice"), ("PERSONAL_OPENAI", "/shop")])

    def test_no_login_session_says_so(self) -> None:
        self.tool("parecord", mic())
        secret.get.side_effect = secret.NoSession("no infisical login session")
        self.cli("start")
        self.assertIn("log in", self.until("error")["error"])

    def test_a_refused_key_is_plain_and_fetched_again_next_time(self) -> None:
        self.tool("parecord", mic())
        Words.refuse = openai_api.refused(401, b"")
        self.cli("start")
        self.assertIn("OpenAI refused the voice key (HTTP 401)", self.until("error")["error"])
        Words.refuse = None
        self.talk()
        self.cli("stop")
        self.assertEqual(self.until("done", "error")["phase"], "done")
        self.assertEqual(secret.get.call_count, 2)

    def test_api_failures_are_plain(self) -> None:
        quoted = {"error": {"message": f"Incorrect API key provided: {KEY_VALUE}"}}
        too_short = {"error": {"message": f"Audio too short ({KEY_VALUE})"}}
        for answer, said in (
            ((401, quoted), "OpenAI refused the voice key (HTTP 401)"),
            ((503, b"down"), "OpenAI's API is down (HTTP 503)"),
            ((429, b"{}"), "out of credit"),
            ((400, too_short), "OpenAI refused the request (HTTP 400): Audio too short (sk-…)"),
            (OSError("Name or service not known"), "can't be reached: Name or service not known"),
            (b"not json", "had no text in it"),
        ):
            with self.subTest(said=said):
                Connection.answers.append(answer)
                with self.assertRaises(VoiceError) as caught:
                    openai_api.transcribe(b"RIFF", KEY_VALUE)
                self.assertIn(said, str(caught.exception))
                self.assertNotIn("Incorrect API key", str(caught.exception))

    # --- reading aloud ---

    def test_speak_plays_a_short_reply_and_deletes_it(self) -> None:
        self.tool("paplay", PLAYER)
        Connection.answers.append(b"0.1 seconds of speech")
        code, out = self.cli("speak", "--text=**Done.** See [the PR](https://example.com/pr/1).")
        self.assertEqual((code, out), (0, {"spoken": True, "whole": True}))
        (asked,) = Connection.asked
        self.assertEqual(asked["path"], "/v1/audio/speech")
        body = json.loads(asked["body"])
        self.assertEqual(body["input"], "Done. See the PR.")
        self.assertEqual((body["model"], body["response_format"]), (openai_api.SPEECH_MODEL, "wav"))
        self.no_sound_on_disk()

    def test_long_or_empty_replies_are_not_read(self) -> None:
        too_long = self.cli("speak", "--text=" + "word " * 200)[1]
        self.assertEqual(too_long, {"spoken": False, "reason": "too long to read aloud"})
        self.assertEqual(self.cli("speak", "--text=  ")[1], {"spoken": False, "reason": "nothing to read aloud"})
        self.assertEqual(Connection.asked, [])

    def test_no_player_says_so(self) -> None:
        Connection.answers.append(b"1")
        code, out = self.cli("speak", "--text=Hello")
        self.assertEqual(code, 1)
        self.assertIn("no audio player is installed", out["error"])

    def test_hush_and_a_new_recording_stop_the_reading(self) -> None:
        self.tool("paplay", PLAYER)
        self.tool("parecord", mic())
        self.cli("serve")
        for name, stopper in (("hush", lambda: self.cli("hush")), ("start", lambda: self.cli("start"))):
            with self.subTest(stopper=name):
                Connection.answers.append(b"30")
                result: list = []
                reader = threading.Thread(target=lambda out=result: out.append(self.speak_quietly()))
                reader.start()
                for _ in range(200):
                    if procs.folders(self.base, "say"):
                        break
                    time.sleep(0.02)
                began = time.monotonic()
                stopper()
                reader.join(5)
                self.assertFalse(reader.is_alive())
                self.assertLess(time.monotonic() - began, 3)
                self.assertEqual(result, [{"spoken": True, "whole": False}])
                self.cli("cancel")
        self.no_sound_on_disk()

    def speak_quietly(self) -> dict:
        """`speak`, straight to the helper: the CLI's output capture is not for a second thread."""
        return server.call(server.socket_path(self.machine, self.home.absolute()), {"do": "speak", "text": "Hello"})

    def test_speakable(self) -> None:
        self.assertEqual(
            speaker.speakable("# Title\n- one\n- `two`\n\n```py\nx = 1\n```\nSee https://example.com"),
            "Title one two (code) See a link",
        )


class Recorder(unittest.TestCase):
    def test_a_header_is_skipped_however_it_arrives(self) -> None:
        wav = recorder.wav(b"\1\0" * 10)
        self.assertEqual(recorder.after_header(wav), b"\1\0" * 10)
        self.assertIsNone(recorder.after_header(wav[:20]))
        self.assertEqual(recorder.after_header(b"\1\0\2\0"), b"\1\0\2\0")


class Version(unittest.TestCase):
    def test_version_says_whether_voice_is_on_and_which_python_to_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for text, want in (
                ("[chat]\nenabled = true\n", {"enabled": False, "send": False}),
                (ON + "voice_send = true\n", {"enabled": True, "send": True, "python": sys.executable}),
            ):
                (home / "manager.toml").write_text(text, encoding="utf-8")
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(chat_cli.main(["--home", str(home), "version", "--json"]), 0)
                self.assertEqual(json.loads(out.getvalue())["voice"], want)


if __name__ == "__main__":
    unittest.main()
