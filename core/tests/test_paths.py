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
        """A worktree is a clone: a pointer to a home that doesn't run on it changes nothing."""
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

    def test_a_script_called_in_the_installed_code_finds_its_manager(self) -> None:
        """The install's code folder is not a home, unless it is a manager itself."""
        with tempfile.TemporaryDirectory() as folder:
            root, shop, other = (Path(folder).resolve() / name for name in ("root", "shop", "other"))
            for clone in (root, other):
                (clone / "core/bin").mkdir(parents=True)
                (clone / ".git").mkdir()
            (shop / ".cos").mkdir(parents=True)
            (shop / ".cos/root").symlink_to(root)
            (shop / "core").symlink_to(".cos/root/core")
            pointer = Path(folder) / "chief-of-staff/home"
            pointer.parent.mkdir()
            pointer.write_text(f"{shop}\n", encoding="utf-8")
            env = {"XDG_CONFIG_HOME": folder}
            self.assertEqual(paths.home(called=root / "core/bin/cos-mcp.py", env=env, root=root), shop)
            self.assertEqual(paths.home(called=other / "core/bin/cos-mcp.py", env=env, root=other), other)
            (root / "manager.toml").touch()
            self.assertEqual(paths.home(env=env, root=root), root)
            (root / "manager.toml").unlink()
            pointer.unlink()
            self.assertEqual(paths.home(env=env, root=root), root)
