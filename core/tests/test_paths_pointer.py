"""Find a package's default install without changing clone selection."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths


class PointerTests(unittest.TestCase):
    def test_default_pointer_and_precedence(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            user, root, install = (base / name for name in ("user", "acme", "shop"))
            env = {"HOME": str(user)}
            install.mkdir()
            pointer = user / ".config/chief-of-staff/home"
            pointer.parent.mkdir(parents=True)
            pointer.write_text(f"{install}\n", encoding="utf-8")
            self.assertEqual(paths.home(root=root, called=root / "core/bin/cos.py", env=env), install)
            self.assertEqual(paths.home(root=root, env={**env, "MANAGER_HOME": "blog"}), Path("blog"))
            self.assertEqual(paths.home(root=root, called=base / "blog/core/bin/cos.py", env=env), base / "blog")
            root.mkdir()
            (root / ".git").touch()
            pointer.write_bytes(b"\xff")
            self.assertEqual(paths.home(root=root, env=env), root)

    def test_xdg_and_explicit_pointer_reject_invalid_paths(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            root, config, install = (base / name for name in ("acme", "settings", "shop"))
            env = {"XDG_CONFIG_HOME": str(config)}
            pointer = config / "chief-of-staff/home"
            pointer.parent.mkdir(parents=True)
            install.mkdir()
            pointer.write_text(f"{install}\n", encoding="utf-8")
            with patch.object(Path, "home", side_effect=AssertionError("absolute XDG config needs no user home")):
                self.assertEqual(paths.home(root=root, env=env), install)
            regular = base / "blog"
            regular.touch()
            for invalid in (
                b"shop\n",
                b"\xff",
                f"{install}\n{install}\n".encode(),
                f"{regular}\n".encode(),
                f"{base / 'missing'}\n".encode(),
                b"/acme\x00",
            ):
                pointer.write_bytes(invalid)
                with self.assertRaises(paths.NoHome):
                    paths.home(root=root, env=env)
            pointer.unlink()
            pointer.mkdir()
            with self.assertRaises(paths.NoHome):
                paths.home(root=root, env=env)
            separate = base / "home"
            separate.write_text(str(install), encoding="utf-8")
            self.assertEqual(paths.home(root=root, env=env, pointer=separate), install)
