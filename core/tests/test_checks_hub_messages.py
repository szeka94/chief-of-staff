"""Check the message mode alone and through cos check."""

from __future__ import annotations

import sys
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from checks.signals_bus import problems
from test_cos_mcp import Base, cos_mcp


class HubMessagesCheck(Base):
    def test_parent_setting_and_allowed_modes(self):
        parent = self.home / "manager.toml"
        self.assertEqual(problems(self.shop), [])
        for mode in ('"mailbox"', '"both"', '"log"', '"other"', "true"):
            parent.write_text(f"[hub]\nmessages = {mode}\n", encoding="utf-8")
            self.assertEqual(bool(problems(self.shop)), mode in ('"other"', "true"))
        parent.write_text("hub = true\n", encoding="utf-8")
        self.assertIn("[hub] must be a section", problems(self.home)[0])

    def test_bad_instance_has_its_existing_diagnostic(self):
        (self.home / "manager.toml").write_text("[instance]\nkind = true\n", encoding="utf-8")
        self.assertIn("[instance] kind", problems(self.home)[0])

    def test_cos_check_reports_invalid_mode(self):
        (self.home / "manager.toml").write_text('[hub]\nmessages = "other"\n', encoding="utf-8")
        out = StringIO()
        command = cos_mcp.cos_cli.Cos(self.home, herdr=self.herdr, out=out)
        self.assertEqual(command.check("shop"), 1)
        self.assertIn('[hub] messages must be "mailbox", "both", or "log"', out.getvalue())
