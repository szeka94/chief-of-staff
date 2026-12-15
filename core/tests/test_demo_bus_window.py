"""Drive the bus inputs through a recording demo window, not a live display."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.manifest import read_record
from demo.model import Beat
from demo.window import active_window
from demo.window_tour import _step
from test_demo_window import Setup


class WindowBusTest(Setup, unittest.TestCase):
    def test_feed_commands_and_shop_tab_lifecycle(self) -> None:
        self.setup()
        self.assertEqual(self.cli("up"), 0, self.err.getvalue())
        window = active_window(self.resolved(), self.deps)
        beat = Beat("160-bus-auto-pass", "TB", "Shop goes away", (), (), "The urgent order moves.")
        feed = self.directory / "feed"
        _step(window, beat, {"op": "set_json", "path": "feed/health.json", "data": {"fail": True}}, auto=True)
        self.assertEqual(read_record(feed / "health.json"), {"fail": True})
        _step(window, beat, {"op": "release_feed", "count": 1}, auto=True)
        self.assertEqual(read_record(feed / "cursor.json"), {"released": [0]})
        _step(window, beat, {"op": "bus_cmd", "args": ["tree"]}, auto=True)
        self.assertEqual(self.fake.calls[-1][0][2:], ["--home", str(self.directory / "home"), "tree"])
        shop_tab = next(row for row in self.fake.spaces if row["name"] == "shop")["tabs"][0]["id"]
        _step(window, beat, {"op": "cos_cmd", "args": ["stop", "shop"]}, auto=True)
        argv = self.fake.calls[-1][0]
        self.assertEqual(argv[:3], ["herdr-app", "do", "tab.close"])
        self.assertEqual(json.loads(argv[3]), {"id": shop_tab, "confirmed": True})
        _step(window, beat, {"op": "cos_cmd", "args": ["run", "shop"]}, auto=True)
        self.assertIn("shop", {row["name"] for row in self.fake.spaces})
