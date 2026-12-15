"""The cos entry point discovers version and selects the home for its stamp."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "core" / "bin" / "cos.py"


class VersionCliTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "ann"
        self.other = Path(folder.name) / "acme"
        spec = importlib.util.spec_from_file_location("cos", SCRIPT)
        self.cos = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cos)

    def invoke(self, *argv):
        out = io.StringIO()
        with (
            patch.object(self.cos, "Cos", side_effect=AssertionError("version must not start Cos")),
            patch.object(sys, "stdout", out),
        ):
            self.assertEqual(self.cos.main(["version", "--json", *argv]), 0)
        return json.loads(out.getvalue())

    def test_explicit_home_overrides_environment(self) -> None:
        stamp = self.home / ".cos" / "version.toml"
        stamp.parent.mkdir(parents=True)
        stamp.write_text(
            'version = "0.1.0"\nprevious = ""\ninstalled = "2030-03-01"\nupdated = "2030-03-01"\nlayout = 2\n',
            encoding="utf-8",
        )
        with patch.dict(os.environ, {"MANAGER_HOME": str(self.other)}, clear=True):
            report = self.invoke("--home", str(self.home))
        self.assertEqual(report["version"], (ROOT / "core" / "VERSION").read_text(encoding="utf-8").strip())
        self.assertEqual(report["home"], str(self.home))
        self.assertEqual(report["stamp"]["layout"], 2)
        self.assertFalse(self.other.exists())

    def test_version_uses_environment_then_called_through_home(self) -> None:
        self.home.mkdir()
        (self.home / "core").symlink_to(ROOT / "core", target_is_directory=True)
        called = self.home / "core" / "bin" / "cos.py"
        with patch.object(self.cos, "__file__", str(called)):
            for env, expected in (({"MANAGER_HOME": str(self.other)}, self.other), ({}, self.home)):
                with patch.dict(os.environ, env, clear=True):
                    self.assertEqual(self.invoke()["home"], str(expected))
