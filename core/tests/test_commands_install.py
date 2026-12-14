"""Exercise the install command without launching the setup interview."""

from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from argparse import ArgumentParser
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))

import paths
from commands import install
from wiring.prefix import Prefix

_real_interview = install._interview


class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.home = base / "ann"
        self.machine = base / "machine"
        self.user = base / "user"
        self.user.mkdir()
        self.env = {"HOME": str(self.user), "MANAGER_HOME": str(base / "blog")}
        machine = patch.object(paths, "machine", return_value=(self.env, self.user, "Linux", Path(sys.executable)))
        self.machine_defaults = machine.start()
        self.addCleanup(machine.stop)
        interview = patch.object(install, "_interview")
        self.interview = interview.start()
        self.addCleanup(interview.stop)
        self.parser = ArgumentParser()
        install.arguments(self.parser)

    def invoke(self, *argv: str) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        args = self.parser.parse_args(["--home", str(self.home), *argv])
        status = install.run(args, ROOT, self.home, out, err=err)
        return status, out.getvalue(), err.getvalue()

    def test_cli_discovers_install_then_checks_the_scaffold(self) -> None:
        spec = importlib.util.spec_from_file_location("cos_install_test", ROOT / "core/bin/cos.py")
        assert spec is not None and spec.loader is not None
        cos = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cos)
        out, err = StringIO(), StringIO()
        with patch.object(sys, "stdout", out), patch.object(sys, "stderr", err):
            self.assertEqual(cos.main(["install", "--home", str(self.home), "--scaffold-only"]), 0)
            with patch.object(cos, "HOME", self.home):
                self.assertEqual(cos.main(["check"]), 0)
        self.assertIn("no initiative", out.getvalue())
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(list(self.user.iterdir()), [])
        self.assertFalse(self.machine.exists())
        self.machine_defaults.assert_not_called()
        self.interview.assert_not_called()

    def test_prefixed_pointer_is_opt_in_and_is_the_only_machine_file(self) -> None:
        argv = ["--scaffold-only", "--prefix", str(self.machine)]
        self.assertEqual(self.invoke(*argv)[0], 0)
        self.assertFalse(self.machine.exists())
        prefix = Prefix.under(self.machine, "Linux")
        pointer = prefix.config / "home"
        for _ in range(2):
            self.assertEqual(self.invoke(*argv, "--default")[0], 0)
        self.assertEqual(pointer.read_text(encoding="utf-8"), f"{self.home}\n")
        self.assertEqual([p for p in self.machine.rglob("*") if p.is_file()], [pointer])
        self.assertEqual(list(self.user.iterdir()), [])
        pointer.write_text("blog\n", encoding="utf-8")
        status, _, error = self.invoke(*argv, "--default")
        self.assertEqual(status, 1)
        self.assertIn("left it alone", error)
        self.assertEqual(pointer.read_text(encoding="utf-8"), "blog\n")

    def test_default_uses_the_machine_config_without_a_prefix(self) -> None:
        self.env["XDG_CONFIG_HOME"] = str(self.user / "settings")
        self.assertEqual(self.invoke("--scaffold-only", "--default")[0], 0)
        pointer = self.user / "settings/chief-of-staff/home"
        self.assertEqual(pointer.read_text(encoding="utf-8"), f"{self.home}\n")

    def test_interview_only_for_an_unfinished_home(self) -> None:
        self.assertEqual(self.invoke()[0], 0)
        self.interview.assert_called_once_with(self.home, self.env, os.execvpe)
        self.assertTrue((self.home / ".cos/version.toml").is_file())
        self.interview.reset_mock()
        self.assertEqual(self.invoke()[0], 0)
        self.interview.assert_called_once_with(self.home, self.env, os.execvpe)
        self.interview.reset_mock()
        (self.home / ".claude/settings.json").touch()
        self.assertEqual(self.invoke()[0], 0)
        self.interview.assert_not_called()

    def test_foreign_folder_never_writes_the_pointer(self) -> None:
        self.home.mkdir()
        (self.home / "state.md").touch()
        status, _, error = self.invoke("--scaffold-only", "--default", "--prefix", str(self.machine))
        self.assertEqual(status, 1)
        self.assertIn("not a split install", error)
        self.assertFalse(self.machine.exists())

    def test_interview_dispatches_from_the_selected_home(self) -> None:
        self.interview.side_effect = _real_interview
        with patch.object(os, "chdir") as chdir, patch.object(os, "execvpe") as replace:
            self.assertEqual(self.invoke()[0], 0)
        chdir.assert_called_once_with(self.home)
        replace.assert_called_once_with("claude", ["claude", "/install"], {**self.env, "MANAGER_HOME": str(self.home)})
