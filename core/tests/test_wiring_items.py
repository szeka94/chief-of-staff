"""Check individual link and file operations and their conflict rules."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from wiring.items import File, Link


class ItemTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()

    def test_link_checks_one_hop_and_only_repairs_when_allowed(self):
        path = self.base / "acme" / "core"
        link = Link("core", path, Path("../shop"))
        self.assertIn("missing", link.check())
        link.apply()
        self.assertFalse(path.exists())
        self.assertIsNone(link.check())
        self.assertEqual(link.apply(), "already wired")
        other = Link("core", path, Path("../blog"))
        self.assertIn("points to", other.check())
        with self.assertRaises(FileExistsError):
            other.apply()
        Link("core", path, other.target, repair=lambda p, _: not p.exists()).apply()
        self.assertIsNone(other.check())
        path.unlink()
        path.mkdir()
        self.assertIn("not a symlink", other.check())

    def test_file_does_not_replace_existing_contents_or_links(self):
        path = self.base / "bin" / "manager"
        script = File("manager", path, "Ann\n", executable=True)
        self.assertIn("missing", script.check())
        script.apply()
        self.assertEqual(path.read_text(encoding="utf-8"), "Ann\n")
        self.assertEqual(script.apply(), "already wired")
        path.chmod(0o600)
        self.assertIn("not executable", script.check())
        script.apply()
        self.assertIsNone(script.check())
        different = File("manager", path, "shop\n", executable=True)
        with self.assertRaises(FileExistsError):
            different.apply()
        target = self.base / "shop"
        path.rename(target)
        path.symlink_to(target)
        with self.assertRaises(FileExistsError):
            script.apply()
        self.assertEqual(target.read_text(encoding="utf-8"), "Ann\n")

    def test_items_refuse_symlinked_parents(self):
        outside = self.base / "shop"
        outside.mkdir()
        alias = self.base / "blog"
        alias.symlink_to(outside)
        item = File("home", alias / "home", "Ann\n")
        with self.assertRaises(NotADirectoryError):
            item.check()
        with self.assertRaises(NotADirectoryError):
            item.apply()
        self.assertEqual(list(outside.iterdir()), [])
