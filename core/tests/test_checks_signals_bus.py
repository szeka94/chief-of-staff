"""Exercise the bus check without importing or running programs."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from checks.signals_bus import check


class SignalsCheckTest(unittest.TestCase):
    def test_absent_and_bad_settings(self) -> None:
        with TemporaryDirectory() as folder:
            home = Path(folder)
            shop = home / "initiatives" / "shop"
            shop.mkdir(parents=True)
            (shop / "manager.toml").write_text("not a TOML setting\n", encoding="utf-8")
            self.assertEqual(check(home), [])
            (home / "manager.toml").write_text('[signals]\nengine = "shop"\n', encoding="utf-8")
            self.assertIn('engine must be "watch" or "bus"', check(home)[0])

    def test_sidecar_declarations_are_checked_before_use(self) -> None:
        with TemporaryDirectory() as folder:
            home = Path(folder)
            path = home / "sources" / "orders.toml"
            path.parent.mkdir()
            path.write_text('schedule = "every 5m"\n', encoding="utf-8")
            self.assertIn("missing adjacent .py program", check(home)[0])
            path.with_suffix(".py").write_text("raise SystemExit(1)\n", encoding="utf-8")
            cases = {
                "wait = 30\n": "unknown setting: wait",
                "schedule = true\n": "schedule must be a string",
                'schedule = "every 5m"\ntimeout = false\n': "timeout must be a positive integer",
                'schedule = "every 5m"\nsecrets = ["shop-order"]\n': "secrets must list valid names",
                'schedule = "every 5m"\non_missed = "later"\n': 'on_missed must be "once" or "skip"',
            }
            for text, problem in cases.items():
                with self.subTest(problem=problem):
                    path.write_text(text, encoding="utf-8")
                    self.assertIn(problem, check(home)[0])

    def test_a_file_a_source_reads_is_not_a_declaration(self) -> None:
        with TemporaryDirectory() as folder:
            home = Path(folder)
            data = home / "initiatives" / "shop" / "sources" / "order_notes.toml"
            data.parent.mkdir(parents=True)
            for text in ("", 'march = "paid late"\n', '[[note]]\norder = 12\ntext = "paid late"\n'):
                with self.subTest(text=text):
                    data.write_text(text, encoding="utf-8")
                    self.assertEqual(check(home), [])

    def test_tree_and_sidecars(self) -> None:
        with TemporaryDirectory() as folder:
            home = Path(folder)
            shop = home / "initiatives" / "shop"
            (shop / "sources").mkdir(parents=True)
            (shop / "manager.toml").write_text(
                f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{home}"\n', encoding="utf-8"
            )
            lookup = home / "signals" / "lookups" / "books.toml"
            lookup.parent.mkdir(parents=True)
            tree = lookup.parent.parent / "tree.py"
            tree.write_text('from bus.tree import Route\nROOT = Route(("im.blog",))\n', encoding="utf-8")
            source = shop / "sources" / "orders.toml"
            for sidecar in (source, lookup):
                sidecar.with_suffix(".py").write_text("raise SystemExit(1)\n", encoding="utf-8")
            source.write_text('schedule = "after lunch"\n', encoding="utf-8")
            lookup.write_text('access = "write"\n', encoding="utf-8")
            self.assertEqual(len(found := check(home)), 3)
            self.assertIn("unknown listener 'im.blog'", found[0])
            self.assertIn("invalid schedule", found[1])
            self.assertIn('access must be "read"', found[2])
            tree.write_text('from bus.tree import Route\nROOT = Route(("im.shop",))\n', encoding="utf-8")
            source.write_text('schedule = "every 5m"\n', encoding="utf-8")
            lookup.write_text('access = "read"\n', encoding="utf-8")
            self.assertEqual(check(home), [])
