"""Snapshot the opted-in owner profile without replacing the unchanged-fork contract."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path

import test_cos_mcp


class OwnerContract(test_cos_mcp.Base):
    """Use the contract's Hub stand-in to snapshot owner slices."""

    def test_opted_in_owner_profile(self) -> None:
        """An owner file changes initialize instructions, not any tool definition."""
        (self.home / "owner.toml").write_text(
            '[owner]\nname = "Ann"\nlanguage = "English"\ntimezone = "Etc/UTC"\n'
            'company = "Acme"\ntools = ["mail", "chat"]\n',
            encoding="utf-8",
        )
        sessions = {
            "manager": self.hub(self.home, "t1"),
            "initiative_manager": self.hub(self.shop, "t2"),
            "worker": self.hub(self.shop, "t3", agent=True, opened_by="t2"),
            "ticket_agent": self.shell("t3"),
        }
        data = {
            name: test_cos_mcp.cos_mcp.Server(session, out=io.StringIO()).instructions()
            for name, session in sessions.items()
        }
        snapshot = Path(__file__).with_name("golden") / "owner-profile.json"
        text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
        if os.environ.get("COS_GOLDEN_WRITE") == "1":
            snapshot.write_text(text, encoding="utf-8")
        self.assertMultiLineEqual(snapshot.read_text(encoding="utf-8"), text)
