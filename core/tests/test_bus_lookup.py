"""Test lookup approval, the process boundary and per-event caching."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.lookup import Lookups, load_lookups
from bus.proc import ProcResult
from bus.source_spec import approve_program


class LookupTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.bus = self.home / ".signals" / "bus"
        self.program = self.home / "signals" / "lookups" / "books.py"
        self.program.parent.mkdir(parents=True)
        self.program.touch()
        self.sidecar = self.program.with_suffix(".toml")

    def _approve(self) -> None:
        approve_program(self.home, self.bus, "lookup:books", now=1)

    def test_exact_hash_and_valid_read_only_sidecar(self) -> None:
        self.assertEqual(load_lookups(self.home, self.bus), {})
        self._approve()
        self.assertEqual(load_lookups(self.home, self.bus)["books"].timeout, 10)
        for invalid in ('access = "write"', 'schedule = "every 1m"', 'secrets = ["not valid"]', "timeout = 0"):
            with self.subTest(invalid=invalid):
                self.sidecar.write_text(invalid, encoding="utf-8")
                self.assertEqual(load_lookups(self.home, self.bus), {})
                self._approve()
                self.assertEqual(load_lookups(self.home, self.bus), {})

    def test_fact_only_wire_and_cache_with_errors_and_changed_program(self) -> None:
        self.sidecar.write_text('timeout = 5\nsecrets = ["SHOP_TOKEN"]\n', encoding="utf-8")
        self._approve()
        responses = iter((ProcResult(0, '{"answer":"yes"}'), ProcResult(-1, timed_out=True), ProcResult(0, "{")))

        def poll(argv, request, *, env, timeout, cwd):
            self.assertEqual(argv, (sys.executable, str(self.program)))
            self.assertEqual(request, {"facts": {"initiative": "shop"}})
            self.assertEqual(env, {"HOME": str(self.home), "SHOP_TOKEN": "made-up"})
            self.assertEqual((timeout, cwd), (5, self.home))
            return next(responses)

        env = {"HOME": str(self.home), "SHOP_TOKEN": "made-up", "BLOG_TOKEN": "not exported"}
        lookups = Lookups(load_lookups(self.home, self.bus), env=env, cwd=self.home, run_proc=poll)
        facts = {"initiative": "shop"}
        self.assertEqual(lookups.ask("books", "orders:1", facts), "yes")
        self.assertEqual(lookups.ask("books", "orders:1", facts), "yes")
        self.assertIsNone(lookups.ask("books", "orders:2", facts))
        self.assertIsNone(lookups.ask("books", "orders:2", facts))
        self.assertIsNone(lookups.ask("books", "orders:3", facts))
        self.assertIsNone(lookups.ask("missing", "orders:3", facts))
        self.program.write_text("# changed\n", encoding="utf-8")
        self.assertIsNone(lookups.ask("books", "orders:4", facts))
