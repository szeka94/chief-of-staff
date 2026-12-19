"""The version command reads only its root and home and reports the result."""

from __future__ import annotations

import json
import sys
import unittest
from argparse import ArgumentParser
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from commands import version as command
from release.version import Stamp, write_stamp


class VersionCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "acme"
        self.home = Path(folder.name) / "ann"
        (self.root / "core").mkdir(parents=True)
        (self.root / "core" / "VERSION").write_text("1.10.0\n", encoding="utf-8")
        self.ap = ArgumentParser()
        command.arguments(self.ap)

    def invoke(self, *argv):
        out, err = StringIO(), StringIO()
        status = command.run(self.ap.parse_args(argv), self.root, self.home, out, err=err)
        return status, out.getvalue(), err.getvalue()

    def test_clone_reports_an_unstamped_home_without_creating_it(self) -> None:
        (self.root / ".git").touch()
        status, out, err = self.invoke("--json")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(
            json.loads(out),
            {
                "version": "1.10.0",
                "root": str(self.root),
                "kind": "clone",
                "home": str(self.home),
                "stamp": None,
                "behind_by": None,
            },
        )
        self.assertFalse(self.home.exists())
        status, out, err = self.invoke()
        self.assertEqual((status, err), (0, ""))
        self.assertIn("Stamp: none (use cos layout to identify a legacy home)", out)
        self.assertIn("release count unavailable", out)

    def test_package_reports_the_stamp_and_compares_versions_numerically(self) -> None:
        stamp = Stamp("1.9.1", "", "2030-03-01", "2030-03-01", 2)
        write_stamp(self.home, stamp)
        status, out, err = self.invoke("--json")
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(json.loads(out)["kind"], "package")
        self.assertEqual(json.loads(out)["stamp"]["version"], "1.9.1")
        self.assertIsNone(json.loads(out)["behind_by"])
        write_stamp(self.home, Stamp("1.10.0", "1.9.1", "2030-03-01", "2030-03-10", 2))
        status, out, err = self.invoke()
        self.assertEqual((status, err), (0, ""))
        self.assertIn("cos 1.10.0", out)
        self.assertIn("previous='1.9.1'", out)
        self.assertIn("Behind by 0 releases", out)
        self.assertEqual(json.loads(self.invoke("--json")[1])["behind_by"], 0)

    def test_bad_stamp_is_reported_on_stderr_even_in_json_mode(self) -> None:
        path = self.home / ".cos" / "version.toml"
        path.parent.mkdir(parents=True)
        path.write_text("version = 1\n", encoding="utf-8")
        status, out, err = self.invoke("--json")
        self.assertEqual((status, out), (1, ""))
        self.assertIn("version.toml", err)
