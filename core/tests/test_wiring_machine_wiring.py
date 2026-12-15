"""Check the machine item order and shortcut ownership rules."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core/lib"))

import paths
from wiring.machine_wiring import machine_items
from wiring.prefix import Prefix


class MachineWiringTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.prefix = Prefix.under(self.base / "machine", "Linux")
        self.home = self.base / "shop"
        self.manager = self.home / "bin/manager"
        self.manager.parent.mkdir(parents=True)
        self.manager.touch()

    def items(self):
        return machine_items(ROOT, self.home, self.prefix, Path("/bin/python3"))

    def test_order_and_pointer_round_trip(self):
        items = self.items()
        self.assertEqual([item.name for item in items[:2]], ["home pointer", "PATH manager"])
        self.assertNotIn("Herdr mod", [item.name for item in items])
        items[0].apply()
        self.assertEqual(paths.home(root=self.base / "acme", pointer=self.prefix.config / "home", env={}), self.home)
        self.prefix.herdr.mkdir(parents=True)
        names = [item.name for item in self.items()]
        self.assertEqual(names[2], "Herdr mod")
        self.assertTrue(names[3].startswith("unit"))
        self.assertTrue(names[-1].startswith("launcher"))

    def test_accepts_an_equivalent_link_and_repairs_only_a_dangling_moved_home(self):
        path = self.prefix.bin / "manager"
        path.parent.mkdir(parents=True)
        alias = self.base / "acme"
        alias.symlink_to(self.home)
        path.symlink_to(alias / "bin/manager")
        item = self.items()[1]
        self.assertIsNone(item.check())
        path.unlink()
        hard_link = self.base / "blog"
        os.link(self.manager, hard_link)
        for foreign in (hard_link, self.base / "blog/bin/manager", Path("../shop/bin/manager")):
            path.symlink_to(foreign)
            with self.assertRaises(FileExistsError):
                item.apply()
            self.assertEqual(path.readlink(), foreign)
            path.unlink()
        path.symlink_to(self.base / "before/shop/bin/manager")
        item.apply()
        self.assertEqual(path.readlink(), self.manager)
