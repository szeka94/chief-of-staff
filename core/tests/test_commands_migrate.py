"""The migrate command previews, advances and preserves an install's stamp."""

from __future__ import annotations

import sys
import unittest
from argparse import ArgumentParser
from importlib import import_module
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from commands import _discovery
from release.version import Stamp, read_stamp, write_stamp


class MigrateCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "root"
        self.home = Path(directory.name) / "ann"
        self.home.mkdir()
        self.folder = self.root / "core" / "migrations"
        self.folder.mkdir(parents=True)
        (self.root / "core" / "VERSION").write_text("1.10.0\n", encoding="utf-8")
        self.parser = ArgumentParser()
        _discovery.register(CORE / "lib" / "commands", import_module, self.parser.add_subparsers().add_parser)
        clock = patch("asks.today", return_value="2030-03-10")
        clock.start()
        self.addCleanup(clock.stop)

    def invoke(self, *args):
        out, err = StringIO(), StringIO()
        opts = self.parser.parse_args(["migrate", "--home", str(self.home), *args])
        status = opts.extra_command(opts, self.root, opts.home, out, err=err)
        return status, out.getvalue(), err.getvalue()

    def step(self, number: str, ident: str, apply: str) -> None:
        (self.folder / f"{number}-{ident}.toml").write_text(
            f'version = "{number}"\nid = "{ident}"\nkind = "auto"\napply = "{apply}"\ndone_when = "test -f {ident}"\n',
            encoding="utf-8",
        )

    def test_preview_then_migrate_to_a_version_and_rerun(self) -> None:
        old = Stamp("1.8.0", "", "2030-03-10", "2030-03-10", 2)
        write_stamp(self.home, old)
        self.step("1.9.0", "shop", "touch shop")
        self.step("1.10.0", "blog", "touch blog")
        self.assertEqual(self.invoke("--dry-run", "--to", "1.9.0"), (0, "Pending: 1.9.0 shop\n", ""))
        self.assertEqual(read_stamp(self.home), old)
        self.assertFalse((self.home / "shop").exists())
        self.assertEqual(self.invoke("--to", "1.9.0"), (0, "Applied: shop\n", ""))
        self.assertEqual(read_stamp(self.home), Stamp("1.9.0", "1.8.0", "2030-03-10", "2030-03-10", 2))
        self.assertFalse((self.home / "blog").exists())
        self.assertEqual(self.invoke(), (0, "Applied: blog\n", ""))
        self.assertEqual(read_stamp(self.home), Stamp("1.10.0", "1.9.0", "2030-03-10", "2030-03-10", 2))
        with patch("asks.today", return_value="2030-03-12") as clock:
            self.assertEqual(self.invoke(), (0, "", ""))
            clock.assert_not_called()

    def test_failure_leaves_the_old_stamp_and_reports_where_it_stopped(self) -> None:
        stamp = Stamp("1.8.0", "", "2030-03-01", "2030-03-01", 2)
        write_stamp(self.home, stamp)
        self.step("1.9.0", "shop", "false")
        self.step("1.10.0", "blog", "touch blog")
        self.assertEqual(self.invoke(), (1, "", "cos migrate: shop: apply exited 1\n"))
        self.assertEqual(read_stamp(self.home), stamp)
        self.assertFalse((self.home / "blog").exists())
        self.step("1.9.0", "shop", "touch shop")
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(read_stamp(self.home), Stamp("1.10.0", "1.8.0", "2030-03-01", "2030-03-10", 2))

    def test_no_release_steps_or_new_stamps_in_combined_homes(self) -> None:
        self.step("1.9.0", "shop", "touch shop")
        self.assertIn("migrate-install", self.invoke()[2])
        self.assertIsNone(read_stamp(self.home))
        old = Stamp("1.8.0", "", "2030-03-10", "2030-03-10", 1)
        write_stamp(self.home, old)
        self.assertIn("migrate-install", self.invoke()[2])
        self.assertEqual(read_stamp(self.home), old)
        self.assertFalse((self.home / "shop").exists())

    def test_invalid_targets_and_missing_home(self) -> None:
        write_stamp(self.home, Stamp("1.8.0", "", "2030-03-10", "2030-03-10", 2))
        for target in ("1.11.0", "latest"):
            with self.subTest(target=target):
                self.assertEqual(self.invoke("--to", target)[0], 1)
        write_stamp(self.home, Stamp("1.9.0", "", "2030-03-01", "2030-03-01", 2))
        self.assertIn("older", self.invoke("--to", "1.8.0")[2])
        self.home = self.home / "missing"
        self.assertIn("home is not a directory", self.invoke()[2])
        self.assertFalse(self.home.exists())
