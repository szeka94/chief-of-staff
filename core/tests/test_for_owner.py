"""Tests for core/bin/for-owner.py. Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import importlib.util
import json
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

from herdr import HerdrError, Snapshot
from owner_pane import open_pane

RUNNER = ROOT / "core" / "bin" / "for-owner.py"
LOADER = SourceFileLoader("for_owner", str(RUNNER))
SPEC = importlib.util.spec_from_loader("for_owner", LOADER)
for_owner = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(for_owner)


class PureTest(unittest.TestCase):
    def test_redact_keeps_the_key_and_drops_the_value(self) -> None:
        text = ("token=abc123  Password: hunter2  https://user:pw@example.com  "
                "ghp_0123456789abcdefghijklmnopqrstuvwxyz  Authorization: Bearer abc.def")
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



class OpenPaneTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.herdr = Mock()
        self.focus = {"id": "tb-other", "terminals": [{"terminal": "t2", "pane": "p-focused"}]}
        self.tab = {"id": "tb-manager", "terminals": [{"terminal": "t1", "pane": "p-manager"}]}
        self.herdr.snapshot.side_effect = self.snapshot
        self.herdr.do.side_effect = self.split
        self.herdr.labels_of.return_value = {"cos": "1", "cos.role": "manager", "cos.pid": str(os.getpid())}
        self.misplace = False

    def snapshot(self):
        return Snapshot(
            [{"id": "space-other", "tabs": [self.focus]}, {"id": "space-manager", "tabs": [self.tab]}],
            {pane["terminal"]: {} for tab in (self.focus, self.tab) for pane in tab["terminals"]},
        )

    def split(self, _action, args):
        # The stand-in targets the other space whenever the split has no explicit pane.
        destination = self.focus if self.misplace or not args.get("pane") else self.tab
        result = {"terminal": "t3", "pane": "p-owner"}
        destination["terminals"].append(result)
        return result

    def open(self):
        return open_pane(self.herdr, self.home, "t1", "printf harmless", path="/tools:/usr/bin",
                         sleep=lambda _: None)

    def test_portfolio_and_initiative_handoffs_ignore_focus_in_another_space(self) -> None:
        for role in ("manager", "initiative-manager"):
            with self.subTest(role=role):
                self.tab["terminals"][:] = [{"terminal": "t1", "pane": "p-manager"}]
                if role == "initiative-manager":
                    (self.home / "manager.toml").write_text(
                        f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home.parent}"\n'
                    )
                    self.herdr.labels_of.return_value.update({"cos.role": role, "cos.initiative": "shop"})
                self.assertEqual(self.open(), {"space": "space-manager", "tab": "tb-manager",
                                               "pane": "p-owner", "terminal": "t3"})
                self.assertEqual(self.herdr.do.call_args.args, (
                    "pane.split", {"direction": "down", "pane": "p-manager",
                                   "argv": ["/usr/bin/env", "PATH=/tools:/usr/bin", sys.executable,
                                            str(self.home / "core/bin/for-owner.py"),
                                            "--home", str(self.home), "printf harmless"]},
                ))
                self.assertEqual(len(self.focus["terminals"]), 1)

    def test_wrong_placement_fails_verification_without_another_split(self) -> None:
        self.misplace = True
        with self.assertRaisesRegex(HerdrError, "could not verify owner terminal t3"):
            self.open()
        self.herdr.do.assert_called_once()

    def test_unregistered_terminal_never_splits(self) -> None:
        self.herdr.labels_of.return_value["cos.role"] = "agent"
        with self.assertRaisesRegex(HerdrError, "not registered"):
            self.open()
        self.herdr.do.assert_not_called()

def drive(argv: list, env: dict, *keys: bytes, hangup: bool = False,
          then: tuple = (b"", b"")) -> str:
    """Run the runner in a pseudo-terminal with these arguments; MANAGER_HOME only if `env` has it.

    `then` = (marker, typed): once the command prints `marker` after Enter, the owner types
    `typed`. Typing at a fixed delay races the command's start (it was lost on macOS)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.pop("MANAGER_HOME", None)
        os.environ.update(env, SHELL="true")  # the closing shell exits
        os.execv(sys.executable, [sys.executable, *argv])
    marker, typed = then
    out, sent, deadline = b"", False, time.time() + 20
    entered = 0  # where the output after Enter starts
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
            entered = len(out)
        if sent and marker and marker in out[entered:]:
            marker = b""
            os.write(fd, typed)
    os.close(fd)
    os.waitpid(pid, 0)
    return out.decode("utf-8", "replace")


class PaneTest(unittest.TestCase):
    """Drives the runner in a pseudo-terminal, the way the owner does in the pane."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "core" / "lib").mkdir(parents=True)
        for name in ("watch.py", "shown_text.py"):
            (self.home / "core/lib" / name).write_text((ROOT / "core/lib" / name).read_text())

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def pane(self, command: str, *keys: bytes, hangup: bool = False, then: tuple = (b"", b"")) -> str:
        return drive([str(RUNNER), command], {"MANAGER_HOME": str(self.home)}, *keys,
                     hangup=hangup, then=then)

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
        # the owner types once the command asks: `name?` is printed only when it runs, just before read
        self.pane("test -t 0 && test -t 1 && printf 'name%s ' '?' && read -r name && echo hi $name", b"\r",
                  then=(b"name? ", b"owner\r"))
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


class HelpTest(unittest.TestCase):
    """`--help` prints the docstring and writes nothing: it is never taken as the owner's command."""

    def test_help_prints_the_docstring_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for flag in (["--help"], ["-h"], ["--home", str(home), "--help"]):
                env = {k: v for k, v in os.environ.items() if k != "MANAGER_HOME"}
                env["MANAGER_HOME"] = str(home)
                r = subprocess.run([sys.executable, str(RUNNER), *flag], env=env, stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, timeout=30)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("Run one command for the owner", r.stdout)
                self.assertNotIn("For you to run", r.stdout)
            self.assertEqual(list(home.iterdir()), [])

    def test_help_in_a_terminal_does_not_leave_a_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            screen = drive([str(RUNNER), "--help"], {"MANAGER_HOME": tmp})
            self.assertIn("Run one command for the owner", screen)
            self.assertNotIn("Press Enter", screen)
            self.assertEqual(list(Path(tmp).iterdir()), [])


class InitiativePaneTest(unittest.TestCase):
    """An initiative manager's pane: its home is initiatives/<i>/ with a `core` link to the manager's
    core, and the new pane has no MANAGER_HOME. The result must return to the home that asked."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        self.manager, self.repo = root / "manager", root / "shop"
        self.home = self.manager / "initiatives" / "shop"
        for rel in ("core/lib/watch.py", "core/bin/for-owner.py", "core/lib/paths.py", "core/lib/shown_text.py"):
            (self.manager / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / rel, self.manager / rel)
        self.home.mkdir(parents=True)
        self.repo.mkdir()
        os.symlink("../../core", self.home / "core")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def landed(self, home: Path) -> tuple:
        signals = home / ".signals"
        return (len(list((signals / "inbox").glob("*.json"))), len(list((signals / "for-owner").glob("*.txt"))))

    def assert_in_the_initiative_home(self) -> None:
        self.assertEqual(self.landed(self.home), (1, 1))
        self.assertEqual(self.landed(self.manager), (0, 0))
        self.assertFalse((self.manager / ".signals").exists())

    def test_home_in_the_argv_returns_the_result_to_the_initiative(self) -> None:
        runner = self.manager / "core/bin/for-owner.py"   # the manager's file itself, not through the link
        screen = drive([str(runner), "--home", str(self.home), "echo hello"], {}, b"\r")
        self.assertIn("[for-owner] exit 0", screen)
        self.assert_in_the_initiative_home()
        record = next((self.home / ".signals/for-owner").glob("*.txt")).read_text()
        self.assertIn("command: echo hello", record)

    def test_home_in_the_argv_wins_over_the_environment(self) -> None:
        runner = self.manager / "core/bin/for-owner.py"
        drive([str(runner), f"--home={self.home}", "true"], {"MANAGER_HOME": str(self.manager)}, b"\r")
        self.assert_in_the_initiative_home()

    def test_called_through_the_core_link_with_no_environment(self) -> None:
        drive([str(self.home / "core/bin/for-owner.py"), "true"], {}, b"\r")
        self.assert_in_the_initiative_home()

    def split_argv(self, cwd: Path, **env: str) -> list:
        """Run the skill's shell snippet and capture its arguments to the opener."""
        skill = (ROOT / ".claude/skills/command-for-owner/SKILL.md").read_text()
        snippet = skill.split("```bash\n", 1)[1].split("```", 1)[0]
        fake = Path(self.tmp.name) / "bin"
        fake.mkdir(exist_ok=True)
        (fake / "python3").write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        (fake / "python3").chmod(0o755)
        environ = {k: v for k, v in os.environ.items() if k != "MANAGER_HOME"}
        environ.update(env, PATH=f"{fake}{os.pathsep}{environ['PATH']}")
        r = subprocess.run(["bash", "-c", snippet.replace("<the command>", "printf harmless")], cwd=cwd,
                           env=environ, capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.splitlines()

    def test_the_skill_passes_the_initiative_managers_home(self) -> None:
        argv = self.split_argv(self.repo, MANAGER_HOME=str(self.home))
        self.assertEqual(argv, [str(self.home / "core/bin/for-owner.py"), "--home", str(self.home),
                                "--open", "printf harmless"])

    def test_the_skill_passes_the_managers_folder_when_no_home_is_set(self) -> None:
        argv = self.split_argv(self.manager)
        self.assertEqual(argv, [str(self.manager / "core/bin/for-owner.py"), "--home", str(self.manager),
                                "--open", "printf harmless"])


if __name__ == "__main__":
    unittest.main()
