"""Test home selection independently of the process environment and working directory."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths


class PathsTest(unittest.TestCase):
    """Exercise each step of the resolver and the unused package pointer."""

    def test_precedence(self) -> None:
        """A called-through core link keeps its home without changing ROOT."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "root"
            (root / "core/bin").mkdir(parents=True)
            (root / ".git").mkdir()
            linked = Path(folder) / "linked"
            linked.mkdir()
            (linked / "core").symlink_to(root / "core", target_is_directory=True)
            called = linked / "core/bin/ask.py"
            env = {"MANAGER_HOME": "blog"}
            self.assertEqual(paths.home("shop", called, env, root), Path("shop"))
            self.assertEqual(paths.home("", called, env, root), Path("blog"))
            self.assertEqual(paths.home(called=called, env={}, root=root), linked)
            self.assertEqual(paths.home(called=root / "core/bin/ask.py", env={}, root=root), root)
            self.assertEqual(paths.home(env={}, root=root), root)
            self.assertEqual(paths.ROOT, Path(__file__).resolve().parents[2])

    def test_clone_marker_and_package_pointer(self) -> None:
        """A worktree is a clone, and neither layout reads a pointer yet."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            marker = root / ".git"
            pointer = root / "pointer"
            pointer.write_text(f"{root / 'shop'}\n", encoding="utf-8")
            marker.touch()
            self.assertEqual(paths.kind(root), "clone")
            self.assertEqual(paths.home(env={}, root=root, pointer=pointer), root)
            marker.unlink()
            self.assertEqual(paths.kind(root), "package")
            with self.assertRaisesRegex(paths.NoHome, "no install found"):
                paths.home(called=root / "core/bin/ask.py", env={}, root=root, pointer=pointer)
