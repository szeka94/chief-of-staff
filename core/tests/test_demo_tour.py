"""Discover and replay each beat against the in-process hub, then play the whole tour."""

from __future__ import annotations

import subprocess
import sys
import unittest
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from demo.beats import load_beats
from demo.cli import CliDeps, run_cli
from demo.model import MachineContext
from demo.tour import fingerprint_tree, guard_leaks, install_path_guard, run_headless

_BEATS = sorted(path.stem for path in (paths.ROOT / "core/demo/tour/beats").glob("*.json"))


class DemoTourTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.user = self.base / "user"
        self.user.mkdir()
        self.live = self.base / "live"
        self.live.mkdir()
        (self.live / "manager.toml").write_text('[instance]\nkind = "manager"\n')
        for name in ("cos-hub", ".herdr"):
            (self.live / name).mkdir()
            (self.live / name / "state").write_text("Ann's blog")
        env = {
            "HOME": str(self.user),
            "MANAGER_HOME": str(self.live),
            "COS_HUB_DIR": str(self.live / "cos-hub"),
            "HERDR_APP_HOME": str(self.live / ".herdr"),
            "HC_SESSION": "default",
            "HC_TERMINAL_ID": "t1",
        }
        self.ctx = MachineContext(env, self.user, self.base, 42, paths.ROOT)
        self.demo = self.base / "demo"
        self.out = StringIO()

    def play(self, end=""):
        before = fingerprint_tree(self.live)
        report = run_headless(self.demo, self.ctx, self.out, upto_beat=end)
        self.assertTrue(report.ok, self.out.getvalue())
        self.assertEqual(report.passed, tuple(_BEATS[: _BEATS.index(end) + 1] if end else _BEATS))
        self.assertEqual(fingerprint_tree(self.live), before)
        self.assertEqual(guard_leaks(self.demo / "guard"), [])
        self.assertEqual(list(self.user.iterdir()), [])

    def test_full_tour(self):
        self.assertTrue(_BEATS)
        self.play()
        self.assertTrue((self.demo / "bin/claude").samefile(paths.ROOT / "core/demo/bin/claude"))
        self.assertEqual(len(self.out.getvalue().splitlines()), len(_BEATS))

    def test_guard(self):
        guard = self.base / "guard"
        path = install_path_guard(guard)
        for name in ("claude", "hc", "herdr-app", "pi"):
            run = subprocess.run([name], env={"PATH": path}, check=False)
            self.assertEqual(run.returncode, 97)
        self.assertEqual(guard_leaks(guard), ["claude", "hc", "herdr-app", "pi"])

    def test_cli_and_refusals(self):
        error = StringIO()
        deps = CliDeps(self.ctx, self.out, error)
        with self.assertRaisesRegex(ValueError, "unknown beat"):
            run_headless(self.demo, self.ctx, self.out, upto_beat="other")
        self.assertFalse(self.demo.exists())
        args = ["--headless", "--dir", str(self.demo)]
        self.assertEqual(run_cli(args, deps), 0, error.getvalue())
        self.assertEqual(run_cli(args, deps), 1)
        self.assertIn("fresh demo folder", error.getvalue())
        self.assertEqual(run_cli(["rm", "--dir", str(self.demo)], deps), 0)
        self.assertFalse(self.demo.exists())

    def test_cli_fails_when_an_observation_is_missing(self):
        status = load_beats(paths.ROOT / "core/demo/tour/beats")[0]
        wrong = replace(status, after=({**status.after[0], "contains": "acme  1/1 running"},))
        deps = CliDeps(self.ctx, self.out, StringIO())
        with patch("demo.tour.load_beats", return_value=[wrong]):
            self.assertEqual(run_cli(["--headless", "--dir", str(self.demo)], deps), 1)
        self.assertIn("FAIL 010-status: unmet check", self.out.getvalue())


def _test_beat(stem):
    def play(self):
        self.play(stem)

    return play


for _stem in _BEATS:
    setattr(DemoTourTests, "test_beat_" + _stem.replace("-", "_"), _test_beat(_stem))
