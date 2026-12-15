"""Migration parsing, ordering, checks, logging and stop-on-failure."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from flat_toml import dumps
from release import migrations


class MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name) / "ann"
        self.home.mkdir()
        self.root = Path(directory.name) / "root"
        self.folder = self.root / "core" / "migrations"
        self.folder.mkdir(parents=True)
        self.log = self.home / ".cos" / "migrations.log"

    def step(self, number: str, ident: str, command: str, *, check: str | None = None) -> None:
        path = self.folder / f"{number}-{ident}.toml"
        path.write_text(
            dumps(
                {
                    "version": number,
                    "id": ident,
                    "kind": "auto",
                    "apply": command,
                    "done_when": check if check is not None else f"test -f {ident}",
                }
            ),
            encoding="utf-8",
        )

    def run_steps(self, upto: str = "1.10.0", **options):
        return migrations.run(self.home, upto, steps=migrations.load(self.root), env={}, **options)

    def entries(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_three_skipped_releases_run_in_order_and_rerun_changes_nothing(self) -> None:
        self.step("1.10.0", "acme", "test -f blog && touch acme")
        self.step("1.8.0", "shop", "touch shop")
        self.step("1.9.0", "blog", "test -f shop && touch blog")
        self.step("2.0.0", "later", "touch later")
        self.add_ask()
        waiting = migrations.pending(self.home, "1.9.0", steps=migrations.load(self.root), env={})
        self.assertEqual([step.id for step in waiting], ["shop", "blog", "settings"])
        self.assertFalse(self.log.exists())
        self.assertEqual(self.run_steps(), migrations.Report(("shop", "blog", "acme")))
        first = self.entries()
        self.assertEqual([row["id"] for row in first], ["shop", "blog", "acme"])
        self.assertTrue(all(row["status"] == "applied" for row in first))
        self.assertFalse((self.home / "later").exists())
        self.assertFalse((self.home / "settings").exists())
        self.assertEqual(self.run_steps(), migrations.Report(()))
        self.assertEqual(self.entries(), first)

    def add_ask(self) -> None:
        (self.folder / "1.9.0-settings.toml").write_text(
            'version = "1.9.0"\nid = "settings"\nkind = "ask"\ndone_when = "test -f settings"\n'
            'question = "Set up shop?"\nrecord_to = "settings"\nrecommended = "Yes: add settings."\n',
            encoding="utf-8",
        )

    def test_failure_stops_before_a_later_check_or_apply(self) -> None:
        self.step("1.8.0", "shop", "touch shop")
        self.step("1.9.0", "blog", "exit 7")
        self.step("1.10.0", "acme", "touch acme", check="touch ran-check; false")
        report = self.run_steps()
        self.assertEqual(report, migrations.Report(("shop",), "blog", "apply exited 7"))
        self.assertEqual(self.entries()[-1]["status"], "failed")
        self.assertFalse((self.home / "ran-check").exists())
        self.assertFalse((self.home / "acme").exists())
        self.step("1.9.0", "blog", "touch blog")
        self.step("1.10.0", "acme", "touch acme")
        self.assertEqual(self.run_steps().applied, ("blog", "acme"))

    def test_apply_must_make_the_check_pass(self) -> None:
        self.step("1.8.0", "shop", "true")
        self.assertEqual(self.run_steps(), migrations.Report((), "shop", "done_when exited 1 after apply"))

    def test_runner_and_log_are_supplied(self) -> None:
        self.step("1.8.0", "shop", "touch shop")
        log = self.home / "run.log"

        def runner(args, **kwargs):
            self.assertEqual(args, ["sh", "-c", "test -f shop"])
            self.assertEqual(kwargs["cwd"], self.home)
            self.assertEqual(kwargs["env"], {})
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])

        report = self.run_steps(runner=runner, log=log)
        self.assertEqual(report.failed, "shop")
        self.assertIn("timed out", report.error)
        self.assertTrue(log.is_file())
        self.assertFalse(self.log.exists())

    def test_invalid_files_fail_loudly(self) -> None:
        self.step("1.8.0", "shop", "touch shop")
        original = self.folder / "1.8.0-shop.toml"
        text = original.read_text(encoding="utf-8")
        for before, after in (("shop", "blog"), ('"auto"', '"other"'), ('"test -f shop"', '""')):
            original.write_text(text.replace(before, after), encoding="utf-8")
            with self.subTest(after=after), self.assertRaisesRegex(ValueError, original.name):
                list(migrations.load(self.root))
        original.rename(self.folder / "shop.toml")
        with self.assertRaisesRegex(ValueError, "shop.toml"):
            list(migrations.load(self.root))

    def test_ids_cannot_be_reused(self) -> None:
        self.step("1.8.0", "shop", "touch shop")
        self.step("1.9.0", "shop", "touch shop")
        with self.assertRaisesRegex(ValueError, "repeated migration id 'shop'"):
            list(migrations.load(self.root))

    def test_shipped_recommendations_are_legacy_asks(self) -> None:
        steps = list(migrations.load(CORE.parent))
        legacy = [step for step in steps if step.version == "0.0.0"]
        self.assertEqual(
            [step.id for step in legacy],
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
        self.assertTrue(all(step.kind == "ask" and step.done_when and not step.apply for step in legacy))
