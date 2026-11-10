"""Tests for core/bin/for-owner.py. Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import importlib.util
import json
import os
import pty
import select
import signal
import sys
import tempfile
import time
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

RUNNER = ROOT / "core" / "bin" / "for-owner.py"
LOADER = SourceFileLoader("for_owner", str(RUNNER))
SPEC = importlib.util.spec_from_loader("for_owner", LOADER)
for_owner = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(for_owner)


class PureTest(unittest.TestCase):
    def test_redact_keeps_the_key_and_drops_the_value(self) -> None:
        text = ("token=abc123  Password: hunter2  Authorization: Bearer abc.def  "
                "https://user:pw@example.com  ghp_0123456789abcdefghijklmnopqrstuvwxyz")
        out = for_owner.redact(text)
        for secret in ("abc123", "hunter2", "abc.def", "user:pw", "ghp_0123"):
            self.assertNotIn(secret, out)
        self.assertIn("token=<redacted>", out)
        self.assertIn("https://<redacted>@example.com", out)

    def test_redact_leaves_ordinary_output(self) -> None:
        text = "Logged in as someone. Tests passed: 12 /a/very/long/path/to/some/where/file.txt"
        self.assertEqual(for_owner.redact(text), text)

    def test_tail_is_what_the_owner_saw(self) -> None:
        raw = b"\x1b[32mok\x1b[0m\r\nprogress 10%\rprogress 100%\r\n\r\n" + b"".join(
            f"line {i}\r\n".encode() for i in range(30))
        last = for_owner.tail(raw)
        self.assertEqual(len(last), 20)
        self.assertEqual(last[-1], "line 29")
        self.assertEqual(for_owner.tail(b"\x1b[1mok\x1b[0m\r\nprogress 10%\rprogress 100%\r\n"),
                         ["ok", "progress 100%"])
        self.assertEqual(for_owner.tail(b""), [])

    def test_the_line_says_what_ran_and_how_it_ended(self) -> None:
        rec = ".signals/for-owner/x.txt"
        ok = for_owner.describe("gh auth login", True, 0, 4.2, "", ["Logged in"], rec)
        self.assertEqual(ok.text, "ran `gh auth login`: exit 0 after 4 s; last line: Logged in")
        self.assertIn(rec, ok.action)
        self.assertEqual((ok.kind, ok.level, ok.wait), ("owner_command", "important", 0))
        self.assertIn("FAILED, exit 2", for_owner.describe("x", True, 2, 1, "", [], rec).text)
        self.assertIn("killed by signal 9", for_owner.describe("x", True, -9, 1, "", [], rec).text)
        no = for_owner.describe("x", False, None, 1, "cancelled with Ctrl+C", [], rec)
        self.assertEqual(no.text, "`x` was not run: cancelled with Ctrl+C")
        long = for_owner.describe("y" * 500, False, None, 1, "why", [], rec)
        self.assertLess(len(long.text), 120)


class PaneTest(unittest.TestCase):
    """Drives the runner in a pseudo-terminal, the way the owner does in the pane."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "core" / "lib").mkdir(parents=True)
        (self.home / "core/lib/watch.py").write_text((ROOT / "core/lib/watch.py").read_text())

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def pane(self, command: str, *keys: bytes, hangup: bool = False) -> str:
        pid, fd = pty.fork()
        if pid == 0:
            os.environ.update(MANAGER_HOME=str(self.home), SHELL="true")  # the closing shell exits
            os.execv(sys.executable, [sys.executable, str(RUNNER), command])
        out, sent, deadline = b"", False, time.time() + 20
        while time.time() < deadline:
            ready, _, _ = select.select([fd], [], [], 0.2)
            if ready:
                try:
                    data = os.read(fd, 4096)
                except OSError:
                    break
                if not data:
                    break
                out += data
            if not sent and b"Press Enter" in out:
                sent = True
                time.sleep(0.2)
                if hangup:
                    os.kill(pid, signal.SIGHUP)
                for key in keys:
                    os.write(fd, key)
                    time.sleep(0.2)
        os.close(fd)
        os.waitpid(pid, 0)
        return out.decode("utf-8", "replace")

    def outcome(self) -> tuple:
        drops = list((self.home / ".signals" / "inbox").glob("*.json"))
        records = list((self.home / ".signals" / "for-owner").glob("*.txt"))
        self.assertEqual((len(drops), len(records)), (1, 1))
        return json.loads(drops[0].read_text()), records[0].read_text()

    def test_enter_runs_it_and_the_result_reaches_the_inbox(self) -> None:
        screen = self.pane("echo hello; echo api_key=s3cr3t; exit 3", b"\r")
        self.assertIn("hello", screen)
        self.assertIn("[for-owner] exit 3", screen)
        line, record = self.outcome()
        self.assertEqual(line["kind"], "owner_command")
        self.assertEqual(line["within"], 0)
        self.assertIn("FAILED, exit 3", line["text"])
        self.assertIn("ran:     yes", record)
        self.assertIn("exit:    3", record)
        self.assertIn("hello", record)
        self.assertNotIn("s3cr3t", record + json.dumps(line))

    def test_the_command_gets_a_terminal_and_the_owners_typing(self) -> None:
        self.pane("test -t 0 && test -t 1 && read -r name && echo hi $name", b"\r", b"owner\r")
        line, record = self.outcome()
        self.assertIn("exit 0", line["text"])
        self.assertIn("hi owner", record)

    def test_ctrl_c_is_recorded_as_not_run(self) -> None:
        screen = self.pane("touch ran", b"\x03")
        self.assertIn("not run: cancelled with Ctrl+C", screen)
        line, record = self.outcome()
        self.assertEqual(line["text"], "`touch ran` was not run: cancelled with Ctrl+C")
        self.assertIn("ran:     no (cancelled with Ctrl+C)", record)
        self.assertFalse((self.home / "ran").exists())

    def test_end_of_input_is_recorded_as_not_run(self) -> None:
        self.pane("touch ran", b"\x04")
        line, _ = self.outcome()
        self.assertIn("was not run: the terminal sent end-of-input", line["text"])

    def test_closing_the_pane_before_enter_is_recorded(self) -> None:
        self.pane("touch ran", hangup=True)
        line, _ = self.outcome()
        self.assertIn("was not run: the pane was closed before Enter (SIGHUP)", line["text"])

    def test_keys_pressed_before_the_prompt_do_not_run_it(self) -> None:
        pid, fd = pty.fork()
        if pid == 0:
            time.sleep(0.5)                        # the owner types before the prompt is up...
            os.environ.update(MANAGER_HOME=str(self.home), SHELL="true")
            os.execv(sys.executable, [sys.executable, str(RUNNER), "touch ran"])
        os.write(fd, b"\r")
        time.sleep(2)
        os.kill(pid, signal.SIGHUP)                # ...nothing ran; then the pane is closed
        deadline = time.time() + 10
        while time.time() < deadline and os.waitpid(pid, os.WNOHANG) == (0, 0):
            try:
                os.read(fd, 4096) if select.select([fd], [], [], 0.2)[0] else None
            except OSError:
                pass
        os.close(fd)
        self.assertFalse((self.home / "ran").exists())
        line, _ = self.outcome()
        self.assertIn("was not run", line["text"])


if __name__ == "__main__":
    unittest.main()
