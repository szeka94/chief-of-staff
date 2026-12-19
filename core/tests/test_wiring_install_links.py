"""Exercise stable links in a temporary split install."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from shlex import quote
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from wiring.install_links import install_items


class InstallLinksTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root, self.home = self.base / "acme", self.base / "Ann's shop"
        self.home.mkdir()
        for relative in ("core/bin/cos.py", "bin/manager", ".claude/skills/shop/SKILL.md", "docs/GUIDE.md"):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    def test_links_and_shim_follow_the_single_root_link(self):
        items = install_items(self.root, self.home)
        self.assertEqual(
            [item.name for item in items],
            [".cos/root", "core", "docs", "skill shop", "agent manager", "bin/cos", "bin/manager"],
        )
        for item in items:
            item.apply()
            self.assertIsNone(item.check())
        for path, target in {
            ".cos/root": self.root,
            "core": Path(".cos/root/core"),
            "docs": Path(".cos/root/docs"),
            ".claude/skills/shop": Path("../../.cos/root/.claude/skills/shop"),
            ".claude/agents/manager.md": Path("../../mission.md"),
        }.items():
            self.assertEqual((self.home / path).readlink(), target)
        shim = (self.home / "bin/manager").read_text(encoding="utf-8")
        self.assertIn(f"export MANAGER_HOME={quote(str(self.home))}", shim)
        self.assertIn('cos wire --home "$MANAGER_HOME" --in-install-only', shim)
        self.assertIn('exec "$MANAGER_HOME/.cos/root/bin/manager" "$@"', shim)
        moved = self.root.rename(self.base / "blog")
        root_link = install_items(moved, self.home)[0]
        root_link.apply()
        self.assertEqual((self.home / "core").resolve(), moved / "core")

    def test_refuses_a_foreign_root_and_requires_a_split_home(self):
        root_link = self.home / ".cos/root"
        root_link.parent.mkdir()
        foreign = self.base / "blog"
        for relative in ("core/bin/cos.py", "bin/manager"):
            path = foreign / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        for target in (foreign, Path("../blog")):
            root_link.symlink_to(target)
            with self.assertRaisesRegex(FileExistsError, "left it alone"):
                install_items(self.root, self.home)[0].apply()
            self.assertEqual(root_link.readlink(), target)
            root_link.unlink()
        with self.assertRaisesRegex(ValueError, "apart"):
            install_items(self.root, self.root)
        with self.assertRaisesRegex(ValueError, "not a directory"):
            install_items(self.root, self.home / "shop")
