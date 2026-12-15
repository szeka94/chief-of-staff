"""Read activity from outgoing log messages and initiative reports."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hubtools.message_activity import latest_writes, report_times
from test_cos_mcp import Base


class ActivityTest(Base):
    """Keep incoming messages and placeholder reports out of activity."""

    def test_activity(self) -> None:
        """Only the initiative manager's own messages and real reports count."""
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
        manager = self.hub(self.home, "t1")
        im = self.hub(self.shop, "t2")
        im.send("manager", "First report", "report", "Shop")
        self.t[0] += 1
        im.send("manager", "Second report", "report", "Shop")
        newest = self.t[0]
        self.t[0] += 1
        manager.send("shop", "Incoming note")
        self.assertEqual(latest_writes(self.home, lambda: self.t[0]), {"shop": newest})
        reports = self.shop / "reports"
        reports.mkdir()
        (reports / ".gitkeep").touch()
        self.assertEqual(report_times(self.shop), [])
        report = reports / "stock.md"
        report.touch()
        self.assertEqual(report_times(self.shop), [report.stat().st_mtime])
