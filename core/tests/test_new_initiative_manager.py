"""Exercise the scaffold in a temporary portfolio that retired mailboxes."""

from __future__ import annotations

import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_cos_mcp import ROOT


class LogScaffoldTest(unittest.TestCase):
    """Create initiative homes in-process, without launching anything."""

    def test_scaffold_omits_mailboxes_and_keeps_existing_entries(self) -> None:
        """The portfolio setting applies to new and existing initiative homes."""
        spec = spec_from_file_location("new_im", ROOT / "core" / "bin" / "new-initiative-manager.py")
        assert spec is not None and spec.loader is not None
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        with TemporaryDirectory() as folder:
            home = Path(folder)
            shop = home / "initiatives" / "shop"
            shop.mkdir(parents=True)
            (home / "core").symlink_to(ROOT / "core")
            (home / ".claude").symlink_to(ROOT / ".claude")
            (home / "manager.toml").write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
            with patch.object(module, "HOME", home):
                module.make("shop", home, "Ann")
                self.assertFalse((shop / "inbox").exists())
                self.assertFalse((shop / "outbox").exists())
                (shop / "inbox").mkdir()
                entry = shop / "inbox" / "stock.md"
                entry.write_text("Keep this record", encoding="utf-8")
                module.make("shop", home, "Ann")
                self.assertEqual(entry.read_text(encoding="utf-8"), "Keep this record")
