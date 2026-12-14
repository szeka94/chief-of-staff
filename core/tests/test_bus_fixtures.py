"""Evaluate real fixture arrays through the tree and router in process."""

from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from bus import fixtures, tree_loader
from bus.levels import BusSettings


class FixtureTests(unittest.TestCase):
    def test_sample_cases_and_failed_branch(self) -> None:
        folder = CORE / "tests" / "data" / "bus-home" / "signals"
        root, problem = tree_loader.load(folder / "tree.py")
        self.assertEqual(problem, "")
        cases = fixtures.load(folder / "fixtures")
        results = fixtures.run(root, cases, known_listeners={"manager", "im.shop"}, settings=BusSettings())
        self.assertEqual([result.problems for result in results], [(), ()])
        broken = replace(cases[0], expect_leaf="route", expect_to=("im.shop",), expect_path="blog")
        (result,) = fixtures.run(root, [broken], known_listeners={"manager", "im.shop"}, settings=BusSettings())
        self.assertEqual(result.path, "shop")
        self.assertEqual(len(result.problems), 3)

    def test_invalid_cases_report_the_file(self) -> None:
        base = {"name": "order", "event": {"source": "shop", "kind": "order"}, "expect_leaf": "keep", "expect_to": []}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "shop.json"
            for patch in (
                {"name": ""},
                {"expect_leaf": 1},
                {"expect_to": [1]},
                {"expect_path": 1},
                {"lookups": [1]},
                {"event": {}},
            ):
                with self.subTest(patch=patch):
                    path.write_text(json.dumps([{**base, **patch}]), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "shop.json"):
                        fixtures.load(path.parent)
            for malformed in ("{}", "[1]"):
                path.write_text(malformed, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "shop.json"):
                    fixtures.load(path.parent)
