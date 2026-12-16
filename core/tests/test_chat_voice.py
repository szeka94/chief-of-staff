"""`chat.py voice`: record, transcribe, read aloud. The recorders and players are stand-ins on a PATH
of their own (no microphone or speaker is touched), OpenAI's API is a stand-in connection (no call
leaves), and the key comes from a stand-in secrets manager. What is checked above all: audio never
outlives the call, and the key is never printed."""

from __future__ import annotations

import dataclasses
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import ClassVar
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import secret
from chat import settings
from chat.voice import GRACE, KEY, MAX_SECONDS, clock, openai_api, procs, recorder, speaker

ROOT = Path(__file__).resolve().parents[2]
_spec = spec_from_file_location("chat_cli_voice", ROOT / "core" / "bin" / "chat.py")
assert _spec is not None
assert _spec.loader is not None
chat_cli = module_from_spec(_spec)
_spec.loader.exec_module(chat_cli)

KEY_VALUE = "sk-test-0123456789abcdef"
ON = "[chat]\nenabled = true\nvoice = true\n"
HEARD = "Szia, ez egy teszt. And some English."

# A recorder: a second of silence at once, then more until SIGINT, when it finishes the WAV's header.
RECORDER = f"""#!{sys.executable}
import signal, sys, time, wave
stop = []
signal.signal(signal.SIGINT, lambda *a: stop.append(1))
w = wave.open(sys.argv[-1], "wb")
w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
w.writeframes(b"\\0\\0" * 16000)
while not stop:
    time.sleep(0.02)
w.close()
"""
# A recorder with no microphone: it says so and exits.
NO_MIC = f"""#!{sys.executable}
import sys
sys.stderr.write("stream error: no source available\\n")
sys.exit(1)
"""
# A recorder that writes a header and nothing else.
SILENT = f"""#!{sys.executable}
import signal, sys, time, wave
stop = []
signal.signal(signal.SIGINT, lambda *a: stop.append(1))
w = wave.open(sys.argv[-1], "wb")
w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
while not stop:
    time.sleep(0.02)
w.close()
"""
# A player that plays for as many seconds as its file says, or until stopped.
PLAYER = f"""#!{sys.executable}
import sys, time
time.sleep(float(open(sys.argv[-1]).read().split()[0] or 0))
"""


class Connection:
    """A stand-in for http.client.HTTPSConnection: what was asked, answered from the test's list
    (a dict or bytes is a 200, a (status, body) pair a refusal, an exception is raised)."""

    asked: ClassVar[list] = []
    answers: ClassVar[list] = []

    def __init__(self, host, timeout=None):
        self.host = host
        self.answer = None

    def request(self, method, path, body=None, headers=None):
        Connection.asked.append({"host": self.host, "method": method, "path": path, "body": body, "headers": headers})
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
        self.addCleanup(lambda: recorder.cancel(self.machine))
        self.secrets = {("/", KEY): KEY_VALUE}
        get = mock.patch.object(secret, "get", side_effect=self.read_secret)
        get.start()
        self.addCleanup(get.stop)
        Connection.asked, Connection.answers = [], []
        api = mock.patch("http.client.HTTPSConnection", Connection)
        api.start()
        self.addCleanup(api.stop)

    # --- stand-ins ---

    def tool(self, name: str, script: str) -> None:
        path = self.bin / name
        path.write_text(script, encoding="utf-8")
        path.chmod(0o755)

    def read_secret(self, name: str, path: str = "/", env: object = None, home: object = None) -> str:
        if (path, name) not in self.secrets:
            raise secret.SecretError(f"infisical could not read {name} (exit 1): secret not found")
        return self.secrets[(path, name)]

    def cli(self, *args: str) -> tuple[int, dict]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = chat_cli.main(["--home", str(self.home), "voice", *args, "--json"])
        self.assertNotIn(KEY_VALUE, out.getvalue() + err.getvalue())
        return code, json.loads(out.getvalue())

    def nothing_left(self) -> None:
        self.assertEqual(list(self.base.iterdir()), [], "audio outlived the call")

    def record(self) -> dict:
        code, out = self.cli("start")
        self.assertEqual(code, 0, out)
        return out

    def recording(self) -> Path:
        folder = recorder.current(self.base)
        assert folder is not None
        return folder

    # --- recording and transcribing ---

    def test_start_then_stop_gives_the_text_and_deletes_the_audio(self) -> None:
        self.tool("pw-record", RECORDER)
        out = self.record()
        self.assertEqual((out["recording"], out["recorder"], out["max_seconds"]), (True, "pw-record", MAX_SECONDS))
        self.recording()
        self.assertEqual(oct(self.base.stat().st_mode & 0o777), "0o700")
        code, out = self.cli("stop")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["text"], HEARD)
        self.assertGreaterEqual(out["seconds"], 1.0)
        self.assertIsInstance(out["latency_ms"], int)
        self.assertFalse(out["send"])
        self.nothing_left()
        (asked,) = Connection.asked
        self.assertEqual(
            (asked["host"], asked["method"], asked["path"]), ("api.openai.com", "POST", "/v1/audio/transcriptions")
        )
        self.assertEqual(asked["headers"]["Authorization"], f"Bearer {KEY_VALUE}")
        self.assertIn(b'name="model"\r\n\r\ngpt-4o-transcribe', asked["body"])
        self.assertIn(b"RIFF", asked["body"])
        self.assertNotIn(b'name="language"', asked["body"])  # detected, not fixed

    def test_send_at_once_is_the_owners_setting(self) -> None:
        (self.home / "manager.toml").write_text(ON + "voice_send = true\n", encoding="utf-8")
        self.tool("pw-record", RECORDER)
        self.record()
        self.assertTrue(self.cli("stop")[1]["send"])

    def test_the_next_recorder_is_tried_when_one_has_no_microphone(self) -> None:
        self.tool("pw-record", NO_MIC)
        self.tool("arecord", RECORDER)
        self.assertEqual(self.record()["recorder"], "arecord")
        self.assertEqual(self.cli("stop")[0], 0)
        self.nothing_left()

    def test_no_microphone_and_no_recorder_say_so(self) -> None:
        code, out = self.cli("start")
        self.assertEqual(code, 1)
        self.assertIn("no recorder is installed", out["error"])
        self.tool("pw-record", NO_MIC)
        self.tool("parecord", NO_MIC)
        code, out = self.cli("start")
        self.assertEqual(code, 1)
        self.assertIn("no microphone could be opened", out["error"])
        self.assertIn("pw-record: stream error: no source available", out["error"])
        self.assertIn("parecord:", out["error"])
        self.nothing_left()

    def test_a_second_start_while_recording_keeps_the_first(self) -> None:
        self.tool("pw-record", RECORDER)
        self.record()
        self.assertTrue(self.record()["already"])
        self.assertEqual(len(list(self.base.iterdir())), 1)

    def test_a_reaper_starts_with_each_recording_and_ends_with_it(self) -> None:
        self.tool("pw-record", RECORDER)
        self.record()
        marker = f"reap\0--folder={self.recording()}"
        reapers = [int(p.name) for p in Path("/proc").glob("[0-9]*") if procs.alive(int(p.name), marker)]
        self.assertEqual(len(reapers), 1)
        self.cli("cancel")
        stop_at = time.monotonic() + 5
        while time.monotonic() < stop_at and procs.alive(reapers[0], marker):
            time.sleep(0.1)
        self.assertFalse(procs.alive(reapers[0], marker))

    def test_too_short_sends_nothing(self) -> None:
        self.tool("pw-record", SILENT)
        self.record()
        code, out = self.cli("stop")
        self.assertEqual(code, 1)
        self.assertIn("too short", out["error"])
        self.assertEqual(Connection.asked, [])
        self.nothing_left()

    def test_nothing_heard_is_an_error_not_an_empty_message(self) -> None:
        self.tool("pw-record", RECORDER)
        self.record()
        Connection.answers.append({"text": "  "})
        code, out = self.cli("stop")
        self.assertEqual(code, 1)
        self.assertIn("nothing was heard", out["error"])
        self.nothing_left()

    def test_stop_without_a_recording(self) -> None:
        self.assertEqual(self.cli("stop"), (1, {"error": "nothing is being recorded"}))

    def test_cancel_deletes_it_and_sends_nothing(self) -> None:
        self.tool("pw-record", RECORDER)
        self.record()
        folder = self.recording()
        pid = procs.state(folder)["pid"]
        self.assertEqual(self.cli("cancel")[1], {"cancelled": True})
        self.assertEqual(Connection.asked, [])
        self.nothing_left()
        self.assertFalse(procs.alive(pid, str(folder)))
        self.assertEqual(self.cli("cancel")[1], {"cancelled": False})

    # --- the switch and the key ---

    def test_off_unless_turned_on(self) -> None:
        self.tool("pw-record", RECORDER)
        for text in ("", "[chat]\nenabled = true\n", "[chat]\nvoice = true\n"):
            with self.subTest(text=text):
                (self.home / "manager.toml").write_text(text, encoding="utf-8")
                code, out = self.cli("start")
                self.assertEqual(code, 1)
                self.assertIn("voice is off", out["error"])
                self.nothing_left()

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

    def test_no_key_stops_the_recording_at_once_and_names_the_key(self) -> None:
        self.tool("pw-record", RECORDER)
        self.secrets.clear()
        code, out = self.cli("start")
        self.assertEqual(code, 1)
        self.assertIn("no voice key: create COS_VOICE_OPENAI_API_KEY", out["error"])
        self.nothing_left()

    def test_the_key_folder_and_the_fallback_are_settings(self) -> None:
        self.tool("pw-record", RECORDER)
        self.secrets = {("/shop", "PERSONAL_OPENAI"): KEY_VALUE}
        (self.home / "manager.toml").write_text(
            ON + 'voice_key_path = "/voice"\nvoice_key_fallback = "/shop/PERSONAL_OPENAI"\n', encoding="utf-8"
        )
        self.record()
        self.assertEqual(self.cli("stop")[0], 0)
        tried = [(c.args[0], c.kwargs["path"]) for c in secret.get.call_args_list]
        self.assertEqual(tried[:2], [(KEY, "/voice"), ("PERSONAL_OPENAI", "/shop")])
        self.secrets = {("/", "OPENAI_API_KEY"): KEY_VALUE}
        (self.home / "manager.toml").write_text(ON, encoding="utf-8")
        self.assertIn("no voice key", self.cli("start")[1]["error"])  # no fallback unless one is set

    def test_no_login_session_says_the_manager_was_told(self) -> None:
        self.tool("pw-record", RECORDER)
        secret.get.side_effect = secret.NoSession("no infisical login session")
        code, out = self.cli("start")
        self.assertEqual(code, 1)
        self.assertIn("log in", out["error"])
        self.nothing_left()

    # --- OpenAI failing ---

    def test_api_failures_are_plain_and_leave_no_audio(self) -> None:
        self.tool("pw-record", RECORDER)
        quoted = {"error": {"message": f"Incorrect API key provided: {KEY_VALUE}"}}
        too_short = {"error": {"message": f"Audio too short ({KEY_VALUE})"}}
        for answer, said in (
            ((401, quoted), "OpenAI refused the voice key (HTTP 401)"),
            ((503, b"down"), "OpenAI's API is down (HTTP 503)"),
            ((429, b"{}"), "out of credit"),
            ((400, too_short), "OpenAI refused the request (HTTP 400): Audio too short (sk-…)"),
            (OSError("Name or service not known"), "can't be reached: Name or service not known"),
            (TimeoutError(), "can't be reached: TimeoutError"),
            (b"not json", "had no text in it"),
        ):
            with self.subTest(said=said):
                self.record()
                Connection.answers.append(answer)
                code, out = self.cli("stop")
                self.assertEqual(code, 1)
                self.assertIn(said, out["error"])
                self.assertNotIn("Incorrect API key", out["error"])
                self.nothing_left()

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
        self.nothing_left()

    def test_long_or_empty_replies_are_not_read(self) -> None:
        self.tool("paplay", PLAYER)
        too_long = self.cli("speak", "--text=" + "word " * 200)[1]
        self.assertEqual(too_long, {"spoken": False, "reason": "too long to read aloud"})
        self.assertEqual(self.cli("speak", "--text=  ")[1], {"spoken": False, "reason": "nothing to read aloud"})
        self.assertEqual(Connection.asked, [])

    def test_no_player_says_so(self) -> None:
        Connection.answers.append(b"1")
        code, out = self.cli("speak", "--text=Hello")
        self.assertEqual(code, 1)
        self.assertIn("no audio player is installed", out["error"])
        self.nothing_left()

    def test_hush_and_a_new_recording_stop_the_reading(self) -> None:
        self.tool("paplay", PLAYER)
        self.tool("pw-record", RECORDER)
        for stopper in (lambda: self.cli("hush"), self.record):
            with self.subTest(stopper=stopper):
                result: list = []
                reader = threading.Thread(target=lambda out=result: out.append(speaker.play(b"30", self.machine)))
                reader.start()
                for _ in range(100):
                    if procs.folders(self.base, "say"):
                        break
                    time.sleep(0.02)
                began = time.monotonic()
                stopper()
                reader.join(5)
                self.assertFalse(reader.is_alive())
                self.assertLess(time.monotonic() - began, 3)
                self.assertEqual(result, [False])
                self.assertEqual(procs.folders(self.base, "say"), [])
                self.cli("cancel")

    def test_speakable(self) -> None:
        self.assertEqual(
            speaker.speakable("# Title\n- one\n- `two`\n\n```py\nx = 1\n```\nSee https://example.com"),
            "Title one two (code) See a link",
        )


class Reaper(unittest.TestCase):
    """The backstop: a recording nobody stops ends at MAX_SECONDS and is deleted GRACE later."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = [1000.0]
        self.machine = dataclasses.replace(clock.system(), runtime=self.root, now=lambda: self.now[0], sleep=self.sleep)

    def sleep(self, _s: float) -> None:
        self.now[0] += 30

    def recording(self, name: str, started: float, pid: int = 999999999) -> Path:
        folder = self.root / name
        folder.mkdir()
        (folder / recorder.AUDIO).write_bytes(b"RIFF")
        procs.write_state(folder, {"pid": pid, "started": started})
        return folder

    def test_stops_at_the_limit_and_deletes_after_the_grace(self) -> None:
        folder = self.recording("rec-x", 1000.0)
        ended: list = []

        def end(pid, marker, machine, wait=0):
            ended.append(self.now[0])
            self.assertTrue(folder.exists())

        with mock.patch.object(procs, "end", side_effect=end):
            recorder.reap(folder, self.machine)
        self.assertEqual(len(ended), 1)
        self.assertGreaterEqual(ended[0], 1000 + MAX_SECONDS)
        self.assertFalse(folder.exists())
        self.assertGreaterEqual(self.now[0], 1000 + MAX_SECONDS + GRACE)

    def test_collected_in_time_it_leaves_alone(self) -> None:
        folder = self.recording("rec-y", 1000.0)

        def sleep(_s: float) -> None:
            self.now[0] += 10
            if self.now[0] >= 1050:
                procs.discard(folder)

        with mock.patch.object(procs, "end") as end:
            recorder.reap(folder, dataclasses.replace(self.machine, sleep=sleep))
        end.assert_not_called()

    def test_a_reused_pid_is_never_signalled(self) -> None:
        self.assertTrue(procs.alive(os.getpid(), "python"))
        self.assertFalse(procs.alive(os.getpid(), "/nowhere/rec-zzz"))
        with mock.patch.object(os, "kill") as kill:
            procs.end(os.getpid(), "/nowhere/rec-zzz", self.machine)
        kill.assert_not_called()

    def test_sweep_deletes_what_a_crash_left(self) -> None:
        self.recording("rec-old", 0.0, pid=0)
        self.recording("rec-new", 990.0, pid=0)
        (self.root / "rec-none").mkdir()
        os.utime(self.root / "rec-none", (0, 0))
        recorder.sweep(self.root, self.machine)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["rec-new"])

    def test_the_reaper_only_takes_a_recording_folder(self) -> None:
        (self.root / "manager.toml").write_text(ON, encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.root)}):
            code = chat_cli.main(["--home", str(self.root), "voice", "reap", f"--folder={self.root}", "--json"])
        self.assertEqual(code, 1)
        self.assertIn("is not a recording's folder", json.loads(out.getvalue())["error"])


class Version(unittest.TestCase):
    def test_version_says_whether_voice_is_on(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for text, want in (
                ("[chat]\nenabled = true\n", {"enabled": False, "send": False}),
                (ON + "voice_send = true\n", {"enabled": True, "send": True}),
            ):
                (home / "manager.toml").write_text(text, encoding="utf-8")
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(chat_cli.main(["--home", str(home), "version", "--json"]), 0)
                self.assertEqual(json.loads(out.getvalue())["voice"], want)


if __name__ == "__main__":
    unittest.main()
