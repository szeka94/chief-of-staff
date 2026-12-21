"""Shipped ask migrations meet the existing recommendation source unchanged."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import asks
from flat_toml import loads
from watch import load_sources


class MigrationRecommendationsTests(unittest.TestCase):
    def setUp(self) -> None:
        source = next(source for source in load_sources(CORE / "sources") if source.name == "recommend")
        self.shipped = type(source).candidates.__globals__["shipped"]

    def test_the_four_existing_recommendations_keep_the_same_asks(self) -> None:
        folder = CORE / "recommendations"
        with patch.object(asks, "today", return_value="2030-03-10"):
            actual = list(self.shipped(folder))
            expected = []
            for path in sorted(folder.glob("*.toml")):
                data = loads(path.read_text(encoding="utf-8"))
                expected.append(
                    asks.new(
                        data["question"],
                        data["recommended"],
                        data["record_to"],
                        why=data["why"],
                        done_when=data["done_when"],
                        origin="recommend",
                        ask_id=data["id"],
                    )
                )
        self.assertEqual(
            [ask["id"] for ask in expected],
            [
                "space-by",
                "approval-relay",
                "attention",
                "hub-signals",
                "signals-bus",
                "loop-watch",
                "mailbox-retirement",
            ],
        )
        self.assertEqual(actual[: len(expected)], expected)
        # then the ask steps of later releases, from core/migrations
        self.assertEqual(
            [ask["id"] for ask in actual[len(expected) :]],
            [
                "board-workers",
                "chat-voice",
                "managed-reload",
                "manager-chip",
                "sidebar-initiatives",
                "space-views",
                "specialists-list",
                "todo-pane",
            ],
        )

    def test_only_asks_reach_recommend(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "core" / "migrations"
            folder.mkdir(parents=True)
            (folder / "1.0.0-shop.toml").write_text(
                'id = "shop"\nversion = "1.0.0"\nkind = "auto"\napply = "touch shop"\ndone_when = "test -f shop"\n',
                encoding="utf-8",
            )
            (folder / "1.0.0-blog.toml").write_text(
                'id = "blog"\nversion = "1.0.0"\nkind = "ask"\ndone_when = "test -f blog"\n'
                'question = "Set up blog?"\nrecommended = "Yes: create blog."\nrecord_to = "blog"\n',
                encoding="utf-8",
            )
            actual = list(self.shipped(root / "core" / "recommendations", root))
            self.assertEqual([ask["id"] for ask in actual], ["blog"])
            self.assertFalse(asks.done_passes(root, actual[0]))
            (root / "blog").touch()
            self.assertTrue(asks.done_passes(root, actual[0]))
