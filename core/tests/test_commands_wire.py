"""Exercise cos wire through discovery, home selection and prefixed wiring."""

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
from commands import wire
from release.version import Stamp, write_stamp
from wiring.prefix import Prefix


class WireTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        write_stamp(self.home, Stamp("0.1.0", "", "2030-03-10", "2030-03-10", 2))
        self.user = self.base / "user"
        self.user.mkdir()
        self.machine = self.base / "machine"
        self.prefix = Prefix.under(self.machine, "Linux")
        (self.home / "manager.toml").write_text('[instance]\nkind = "manager"\n', encoding="utf-8")
        self.env = {"HOME": str(self.user), "MANAGER_HOME": str(self.home), "HERDR_APP_HOME": str(self.user / "window")}
        for scope in (
            patch.dict(os.environ, self.env, clear=True),
            patch.object(paths, "machine", return_value=(self.env, self.user, "Linux", Path("/bin/python3"))),
        ):
            scope.start()
            self.addCleanup(scope.stop)
        self.parser = ArgumentParser()
        wire.arguments(self.parser)

    def invoke(self, *argv):
        out, err = StringIO(), StringIO()
        args = self.parser.parse_args(["--prefix", str(self.machine), *argv])
        result = wire.run(args, ROOT, self.home, out, err=err)
        return result, out.getvalue(), err.getvalue()

    def test_discovery_and_ordered_checks_then_idempotent_apply(self):
        spec = importlib.util.spec_from_file_location("cos", ROOT / "core/bin/cos.py")
        cos = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cos)
        out, err = StringIO(), StringIO()
        argv = ["wire", "--prefix", str(self.machine)]
        with patch.object(sys, "stdout", out), patch.object(sys, "stderr", err):
            self.assertEqual(cos.main([*argv, "--check"]), 1)
            labels = [line.split(":", 1)[0] for line in err.getvalue().splitlines()]
            self.assertEqual(labels[:3], [".cos/root", "core", "docs"])
            self.assertIn("skill session-start", labels)
            self.assertIn("agent manager", labels)
            self.assertEqual(
                labels[-7:],
                [
                    "bin/manager",
                    "home pointer",
                    "PATH manager",
                    "unit chief-of-staff-archive.path",
                    "unit chief-of-staff-archive.service",
                    "unit chief-of-staff-archive.timer",
                    "launcher chief-of-staff.desktop",
                ],
            )
            self.assertFalse(self.machine.exists())
            self.assertEqual(cos.main(argv), 0)
            self.assertIn("Units are staged under --prefix", out.getvalue())
            self.assertIn("systemctl --user enable --now", out.getvalue())
        self.assertTrue((self.home / "core").is_symlink())
        self.assertEqual(self.invoke("--check"), (0, "", ""))
        before = self.snapshot()
        status, again, err_text = self.invoke()
        self.assertEqual((status, err_text), (0, ""))
        self.assertIn("already wired", again)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(list(self.user.iterdir()), [])
        self.assertEqual(sorted(path.name for path in self.base.iterdir()), ["home", "machine", "user"])

    def snapshot(self):
        result = {}
        for path in sorted(self.base.rglob("*")):
            info = path.lstat()
            contents = path.readlink() if path.is_symlink() else path.read_bytes() if path.is_file() else None
            result[path] = (info.st_ino, info.st_mode, info.st_mtime_ns, contents)
        return result

    def test_in_install_only_does_not_plan_machine_items(self):
        self.assertEqual(self.invoke("--in-install-only")[0], 0)
        self.assertEqual(self.invoke("--in-install-only", "--check"), (0, "", ""))
        self.assertFalse(self.machine.exists())
        with patch.object(paths, "machine", side_effect=AssertionError("no machine defaults")):
            self.assertEqual(self.invoke("--in-install-only", "--check"), (0, "", ""))

    def test_keyed_home_requires_an_explicit_prefix_for_machine_items(self):
        with (self.home / "manager.toml").open("a", encoding="utf-8") as config:
            config.write('\n[machine]\nkey = "shop"\n')
        with self.assertRaisesRegex(ValueError, "a keyed home needs --in-install-only or its own --prefix"):
            wire._plan(self.parser.parse_args([]), ROOT, self.home)
        inherited = Path(self.env["HERDR_APP_HOME"])
        inherited.mkdir()
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke("--check"), (0, "", ""))
        self.assertEqual(list(inherited.iterdir()), [])

    def test_primary_plan_does_not_use_inherited_keyed_herdr(self):
        inherited = Path(self.env["HERDR_APP_HOME"])
        inherited.mkdir()
        self.env.update(HC_SESSION="cos-shop", COS_HUB_DIR=str(self.base / "cos-hub-shop"))
        herdr = self.user / ".config/herdr-app"
        herdr.mkdir(parents=True)
        plan, _ = wire._plan(self.parser.parse_args([]), ROOT, self.home)
        self.assertEqual([item.herdr for item in plan if item.name == "Herdr mod"], [herdr])

    def test_conflicts_are_reported_and_never_follow_a_parent_link(self):
        self.machine.mkdir()
        (self.machine / ".config").symlink_to(self.user)
        status, out, err = self.invoke()
        self.assertEqual(status, 1)
        self.assertIn("home pointer", err)
        self.assertNotIn("systemctl", out)
        self.assertEqual(list(self.user.iterdir()), [])
        (self.machine / ".config").unlink()
        pointer = self.prefix.config / "home"
        pointer.parent.mkdir(parents=True)
        pointer.write_text("blog\n", encoding="utf-8")
        self.assertEqual(self.invoke()[0], 1)
        self.assertEqual(pointer.read_text(encoding="utf-8"), "blog\n")

    def test_refuses_to_wire_the_clone_itself(self):
        out, err = StringIO(), StringIO()
        args = self.parser.parse_args(["--prefix", str(self.machine)])
        self.assertEqual(wire.run(args, ROOT, ROOT / "core/..", out, err=err), 1)
        self.assertIn("apart from the framework", err.getvalue())
        self.assertFalse(self.machine.exists())
