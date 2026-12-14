"""Use the new read-only commands against a temporary sample install."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]


class BusToolingCliTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        shutil.copytree(CORE / "tests" / "data" / "bus-home", self.home)
        shop = self.home / "initiatives" / "shop" / "manager.toml"
        shop.write_text(shop.read_text(encoding="utf-8").replace("/tmp/ann-home", str(self.home)), encoding="utf-8")
        env = patch.dict(os.environ, {"HOME": str(self.home), "TZ": "UTC"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        spec = importlib.util.spec_from_file_location("cos_bus_tooling", CORE / "bin" / "cos-bus.py")
        self.cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cli)

    def _invoke(self, command: str, *args: str) -> tuple[int, str, str]:
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            status = self.cli.main([command, "--home", str(self.home), *args])
        return status, out.getvalue(), err.getvalue()

    def test_fixtures_and_diagram_leave_no_state(self) -> None:
        code, diagram, err = self._invoke("tree", "--mermaid")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(diagram.startswith("graph TD"))
        self.assertIn("Lookup books", self._invoke("tree")[1])
        code, result, err = self._invoke("fixtures")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("statement_in_books (shop): ok", result)
        path = self.home / "signals" / "fixtures" / "sample.json"
        path.write_text(
            path.read_text(encoding="utf-8").replace('"expect_leaf": "drop"', '"expect_leaf": "keep"'), encoding="utf-8"
        )
        code, result, _ = self._invoke("fixtures")
        self.assertEqual(code, 1)
        self.assertIn("(shop): expected leaf", result)
        self.assertFalse((self.home / ".signals").exists())

    def test_replay_and_digest_report_history_without_writing(self) -> None:
        now = 1_901_318_400.0
        with patch.object(self.cli.time, "time", return_value=now):
            self.assertEqual(self._invoke("emit", "--kind", "order", "--text", "Order", "--key", "one")[0], 0)
            classic = self.home / ".signals" / "log.jsonl"
            classic.write_text(json.dumps({"ts": now, "tag": "shop"}) + "\n", encoding="utf-8")
            changed = self.home / "candidate.py"
            changed.write_text('from bus.tree import Drop\nROOT = Drop("routine")\n', encoding="utf-8")
            files = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
            code, result, err = self._invoke("replay", "--days", "7", "--tree", str(changed))
            self.assertEqual((code, err), (0, ""))
            diff = json.loads(result)
            self.assertEqual(diff["skipped"], 1)
            self.assertEqual([row["event_id"] for row in diff["newly_dropped"]], ["emit:one"])
            code, report, err = self._invoke("digest", "--date", "2030-04-01")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("Bus digest 2030-04-01", report)
            self.assertEqual({p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}, files)

    def test_tree_draws_actual_manager_fallback_when_the_install_tree_is_missing(self) -> None:
        (self.home / "signals" / "tree.py").unlink()
        code, output, error = self._invoke("tree")
        self.assertEqual((code, output), (0, "Route: manager\n"))
        self.assertIn("using the manager route", error)
        code, _, error = self._invoke("fixtures")
        self.assertEqual(code, 1)
        self.assertIn("FileNotFoundError", error)
