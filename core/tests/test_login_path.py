"""Command parts run with the owner's login PATH, whatever started the hub (core/lib/login_path.py)."""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import login_path
from hubtools import initiatives
from initiative import Part

_spec = importlib.util.spec_from_file_location("cos_login_path", ROOT / "core" / "bin" / "cos.py")
assert _spec is not None and _spec.loader is not None
cos = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cos)

SERVICE = "/usr/bin:/bin"  # what a service manager starts the hub with


class LoginPath(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="login-path-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.tools = self.tmp / "tools"
        self.tool(self.tools, "only-in-shell")
        login_path._kept.clear()
        self.addCleanup(login_path._kept.clear)

    def tool(self, folder: Path, name: str, body: str = "exit 0") -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
        return path

    def env(self, body: str | None = None) -> dict[str, str]:
        """A hub's environment, whose owner's shell files put `tools` on PATH."""
        body = body or f'echo "Welcome back"; PATH="{self.tools}:$PATH"; eval "$2"'
        return {"HOME": str(self.tmp), "PATH": SERVICE, "SHELL": str(self.tool(self.tmp, "shell", body))}

    def cos(self) -> cos.Cos:
        self.out = io.StringIO()
        return cos.Cos(self.tmp, out=self.out)

    def part(self, **keys: object) -> Part:
        part = Part(name="services")
        part.folder, part.wait = self.tmp, 1
        part.run = "only-in-shell && touch up"
        part.up = "only-in-shell && test -f up"
        for key, value in keys.items():
            setattr(part, key, value)
        return part

    def test_a_command_part_finds_a_tool_only_the_login_shell_has(self) -> None:
        with mock.patch.dict(os.environ, self.env()):
            self.assertTrue(self.cos().start_command("shop", self.part()), self.out.getvalue())

    def test_a_check_the_hub_runs_finds_it_too(self) -> None:
        me = self.cos()
        with mock.patch.dict(os.environ, self.env()):
            code, _ = initiatives._run_check(me.place, "only-in-shell", self.tmp, {})
        self.assertEqual(code, 0)

    def test_a_path_the_part_sets_is_kept_whole(self) -> None:
        with mock.patch.dict(os.environ, self.env()):
            self.assertFalse(self.cos().start_command("shop", self.part(env={"PATH": SERVICE})))
        self.assertEqual(login_path._kept, {})  # the shell was not even asked

    def test_a_silent_shell_leaves_the_path_and_a_failed_start_says_so(self) -> None:
        with mock.patch.dict(os.environ, self.env("exit 1")):
            self.assertFalse(self.cos().start_command("shop", self.part()))
        self.assertIn("your login shell gave no PATH", self.out.getvalue())

    def test_a_real_shells_own_files_count(self) -> None:
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("no bash")
        (self.tmp / ".bash_profile").write_text(f'PATH="{self.tools}:$PATH"\n')
        found = login_path.read({"HOME": str(self.tmp), "SHELL": bash, "PATH": SERVICE})
        self.assertIn(str(self.tools), found.split(os.pathsep))

    def test_a_shell_that_hangs_is_given_up_on(self) -> None:
        begun = time.monotonic()
        self.assertEqual(login_path.read(self.env("sleep 30"), timeout=0.3), "")
        self.assertLess(time.monotonic() - begun, 5)

    def test_a_daemon_the_shell_files_start_does_not_hold_it_up(self) -> None:
        begun = time.monotonic()
        found = login_path.read(self.env(f'sleep 8 & PATH="{self.tools}"; eval "$2"'))
        self.assertEqual(found, str(self.tools))
        self.assertLess(time.monotonic() - begun, 5)

    def test_the_shell_is_asked_once_then_again_after_a_while(self) -> None:
        env = self.env(f'echo x >> {self.tmp}/asked; eval "$2"')
        with mock.patch.object(login_path.clock, "monotonic", side_effect=[0.0, 1.0, login_path.KEEP + 1]):
            for _ in range(3):
                login_path.read(env)
        self.assertEqual((self.tmp / "asked").read_text().split(), ["x", "x"])

    def test_own_extra_folders_stay_in_front(self) -> None:
        self.assertEqual(login_path.merged("/venv/bin:/usr/bin", "/nvm/bin:/usr/bin"), "/venv/bin:/nvm/bin:/usr/bin")
        self.assertEqual(login_path.merged("/usr/bin:/nvm/bin", "/nvm/bin:/usr/bin"), "/usr/bin:/nvm/bin")
        self.assertEqual(login_path.merged(SERVICE, ""), SERVICE)


if __name__ == "__main__":
    unittest.main()
