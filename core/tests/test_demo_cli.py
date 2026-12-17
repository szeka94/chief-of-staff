"""Test the demo commands and the home they hand to cos check."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from demo.cli import CliDeps, run_cli
from demo.manifest import load_manifest
from demo.model import MachineContext, derive_key


class CliTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        temp = Path(folder.name).resolve()
        user = temp / "user"
        runtime = temp / "runtime"
        self.target = temp / "demo"
        self.out, self.err = StringIO(), StringIO()
        user.mkdir()
        runtime.mkdir()
        self.env = {"HOME": str(user), "XDG_RUNTIME_DIR": str(runtime)}
        self.deps = CliDeps(MachineContext(self.env, user, temp, 42, paths.ROOT), self.out, self.err)

    def test_lifecycle_and_cos_check(self):
        self.assertEqual(run_cli(["--dir", str(self.target), "init"], self.deps), 0, self.err.getvalue())
        manifest = load_manifest(self.target)
        hub = manifest.outside[0].path
        self.assertTrue(hub.is_dir())
        self.assertEqual(manifest.outside[0].ino, hub.stat().st_ino)
        self.assertEqual(run_cli(["init", "--dir", str(self.target)], self.deps), 0)
        self.assertEqual(run_cli(["status", "--dir", str(self.target)], self.deps), 0)
        self.assertIn(f"Hub: {hub}", self.out.getvalue())
        self.check_cos()
        self.assertEqual(run_cli(["rm", "--dir", str(self.target)], self.deps), 0, self.err.getvalue())
        self.assertFalse(hub.exists())
        self.assertFalse(self.target.exists())
        self.assertEqual(run_cli(["rm", "--dir", str(self.target)], self.deps), 0)

    def check_cos(self):
        spec = importlib.util.spec_from_file_location("demo_cos", paths.ROOT / "core" / "bin" / "cos.py")
        cos = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cos)
        output = StringIO()
        with patch.dict("os.environ", self.env, clear=True):
            home = self.target / "home"
            self.assertEqual(cos.Cos(home, herdr=object(), out=output).check(None), 0, output.getvalue())
        said = [line.split(":")[0] for line in output.getvalue().splitlines()]
        self.assertEqual(said, ["acme", "blog", "shop", "views"])

    def test_refuses_without_writing(self):
        self.env["COS_DEMO_DIR"] = str(self.target)
        self.assertEqual(run_cli(["status"], self.deps), 1)
        self.target.mkdir()
        self.assertEqual(run_cli(["rm"], self.deps), 1)
        runtime = Path(self.env["XDG_RUNTIME_DIR"])
        live = runtime / f"cos-hub-{derive_key(self.target)}"
        live.mkdir()
        sentinel = live / "ann"
        sentinel.write_text("shop")
        self.assertEqual(run_cli(["init"], self.deps), 1)
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertEqual(sentinel.read_text(), "shop")

    def test_no_runtime_base_is_created(self):
        self.env.pop("XDG_RUNTIME_DIR")
        args = ["--dir", str(self.target)]
        self.assertEqual(run_cli(["init", *args], self.deps), 0, self.err.getvalue())
        self.assertEqual(load_manifest(self.target).outside, ())
        self.assertEqual(run_cli(["rm", *args], self.deps), 0)
        self.assertEqual(list(self.deps.ctx.user_home.iterdir()), [])
