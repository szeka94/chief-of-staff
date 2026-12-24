"""The owner's pane finds what the asking agent finds, and a command that can't start gets no pane."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import login_path
import owner_command
import owner_pane

SYSTEM = "/usr/local/bin:/usr/bin:/bin"


class OwnerCommand(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="owner-command-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.agent = self.tool(self.tmp / "agent", "only-agent", "echo from the agent")
        self.login = self.tool(self.tmp / "login", "only-login", "echo from the login shell")
        login_path._kept.clear()
        self.addCleanup(login_path._kept.clear)
        shell = self.tool(self.tmp, "shell", f'PATH="{self.login.parent}:$PATH"; eval "$2"')
        self.env = {"HOME": str(self.tmp), "SHELL": str(shell), "PATH": f"{self.agent.parent}:{SYSTEM}"}

    def tool(self, folder: Path, name: str, body: str) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
        return path

    def missing(self, command: str) -> tuple[str, bool] | None:
        return owner_command.missing(command, owner_command.search_path(self.env))

    def request(self, command: str) -> tuple[int, str, mock.Mock]:
        """Ask for a pane with Herdr stubbed; the status, what the agent reads, and the opener."""
        err = io.StringIO()
        with (
            mock.patch.object(owner_pane.instance, "place_for"),
            mock.patch.object(owner_pane, "Herdr"),
            mock.patch.object(owner_pane, "open_pane", return_value={"terminal": "t3"}) as opened,
        ):
            status = owner_pane.request(self.tmp, command, self.env, io.StringIO(), err, sleep=lambda _: None)
        return status, err.getvalue(), opened

    def test_the_pane_finds_a_program_only_the_opener_or_the_login_shell_has(self) -> None:
        for command, said in (("only-agent", "from the agent"), ("only-login", "from the login shell")):
            with self.subTest(command=command):
                status, err, opened = self.request(command)
                self.assertEqual((status, err), (0, ""))
                # What the pane's process does, started the way Herdr starts it: with a short PATH.
                argv = ["/usr/bin/env", f"PATH={opened.call_args.kwargs['path']}", "bash", "-c", command]
                ran = subprocess.run(argv, env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, check=False)
                self.assertEqual((ran.returncode, ran.stdout.strip()), (0, said))

    def test_the_owners_own_programs_win_over_an_agents_wrappers(self) -> None:
        self.tool(self.agent.parent, "both", "echo agent")
        theirs = self.tool(self.login.parent, "both", "echo login")
        self.assertEqual(shutil.which("both", path=owner_command.search_path(self.env)), str(theirs))

    def test_without_an_answer_from_the_shell_the_openers_path_is_kept(self) -> None:
        self.env["SHELL"] = "/nonexistent"
        self.assertEqual(owner_command.search_path(self.env), self.env["PATH"])
        status, err, _ = self.request("only-agent")
        self.assertEqual(status, 0)
        self.assertIn("login shell gave no PATH", err)

    def test_a_path_that_exists_but_cannot_run_is_not_called_missing(self) -> None:
        (self.tmp / "notes.txt").write_text("x")
        for word in (f"{self.tmp}/notes.txt", str(self.tmp)):
            with self.subTest(word=word):
                status, err, opened = self.request(f"{word} login")
                self.assertEqual(status, 1)
                self.assertIn("exists but is not executable", err)
                opened.assert_not_called()

    def test_a_program_nobody_has_opens_no_pane_and_is_named(self) -> None:
        status, err, opened = self.request("cd /tmp && nosuch-tool auth login")
        self.assertEqual(status, 1)
        self.assertIn("`nosuch-tool` is not found", err)
        opened.assert_not_called()

    def test_a_program_an_earlier_step_may_install_opens_with_a_warning(self) -> None:
        status, err, opened = self.request("only-agent && nosuch-tool login")
        self.assertEqual(status, 0)
        self.assertIn("`nosuch-tool` can't run now", err)
        opened.assert_called_once()

    def test_the_program_is_found_behind_builtins_assignments_and_wrappers(self) -> None:
        for command in (
            "nosuch x",
            "nosuch; ls",
            "FOO=1 nosuch x",
            "env FOO=1 nosuch",
            "exec nosuch",
            "time exec nosuch",
            "[ -d /tmp ] && nosuch",
            "read -r a && nosuch $a",
            "echo a | nosuch",
            "echo a \\\n b\nnosuch",
            'nosuch "$(cat file)"',
            "nosuch 'unclosed",
            "echo ';' && nosuch",
        ):
            with self.subTest(command=command):
                self.assertEqual(self.missing(command), ("nosuch", True))
        for word in ("/nonexistent/tool", "~/nonexistent-tool"):
            with self.subTest(word=word):
                self.assertEqual(self.missing(f"{word} login"), (word, True))

    def test_what_cannot_be_told_is_let_through(self) -> None:
        for command in (
            "$TOOL login",
            '"$HOME/bin/x" login',
            "./script.sh",
            "export PATH=/opt/x:$PATH && nosuch",
            ". ./env.sh && nosuch",
            "if true; then nosuch; fi",
            "f() { ls; }; f",
            "2>/dev/null nosuch",
            "(nosuch)",
            "command -v nosuch || true",
            "echo `ls; nosuch`",
            "nosuch$(date)",
            'T="$(jq -r ".a | keys | length" f.json)" git push',
            'echo "${A:-"b; nosuch"}"',
            "echo ${a//;/ nosuch}",
            "cat <<E\nnosuch\nE",
            "ls # it's fine; nosuch",
            "echo $'it\\'s'; nosuch",
            "echo 'unclosed; nosuch",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.missing(command))

    def test_ordinary_commands_pass(self) -> None:
        for command in (
            "printf 'a; nosuch' && echo \"b && nosuch\"",
            "printf ';' nosuch",
            "echo \\; nosuch",
            "ls -l 2>&1 | cat > /dev/null",
            "true; true &",
            "test -t 0 && read -r name && echo hi $name",
        ):
            with self.subTest(command=command):
                self.assertIsNone(self.missing(command))

    def test_the_command_line_refuses_before_it_looks_for_a_pane(self) -> None:
        (self.tmp / "manager.toml").write_text("")
        runner = [sys.executable, str(ROOT / "core/bin/for-owner.py"), "--home", str(self.tmp)]
        env = {**os.environ, **self.env, "PATH": f"{self.env['PATH']}:{os.environ['PATH']}"}
        ran = subprocess.run(
            [*runner, "--open", "nosuch-tool login"], env=env, capture_output=True, text=True, timeout=60, check=False
        )
        self.assertEqual((ran.returncode, ran.stdout), (1, ""), json.dumps(ran.stderr))
        self.assertIn("`nosuch-tool` is not found", ran.stderr)


if __name__ == "__main__":
    unittest.main()
