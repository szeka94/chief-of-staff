"""Exercise the Herdr adapter with an isolated Herdr home and no live app."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention
from wiring.panel import Panel


class PanelTests(unittest.TestCase):
    def test_uses_existing_helpers_and_skips_reload_when_correct(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            herdr, home = base / "window", base / "shop"
            target = herdr / "mods/attention"
            mod = home / "core/herdr/attention"
            herdr.mkdir()
            mod.mkdir(parents=True)
            panel = Panel(home, herdr)
            with patch.object(attention, "make_token"):
                self.assertIn("cos-home", panel.check())
                self.assertIn("linked", panel.apply())
                self.assertEqual(target.readlink(), mod)
                self.assertIsNone(panel.check())
                self.assertEqual(panel.apply(), "already wired")
            target.unlink()
            self.assertIn("does not point", panel.check())
            target.mkdir()
            with self.assertRaisesRegex(ValueError, "left it alone"):
                panel.apply()
            pointer = herdr / "cos-home"
            pointer.write_text(f"{base / 'blog'}\n", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                panel.apply()
            self.assertEqual(pointer.read_text(encoding="utf-8"), f"{base / 'blog'}\n")

    def test_does_not_replace_another_homes_mod_link(self):
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            herdr = base / "window"
            link = herdr / "mods/attention"
            link.parent.mkdir(parents=True)
            foreign = base / "blog/core/herdr/attention"
            foreign.mkdir(parents=True)
            link.symlink_to(foreign)
            with patch.object(attention, "install_mod") as install:
                with self.assertRaisesRegex(FileExistsError, "left it alone"):
                    Panel(base / "shop", herdr).apply()
                install.assert_not_called()
            self.assertEqual(link.readlink(), foreign)
            self.assertFalse((herdr / "cos-home").exists())
