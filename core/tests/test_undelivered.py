"""A message that never reached a manager's session shows up there all the same."""

from __future__ import annotations

import os
import sys
import time
import unittest
from pathlib import Path

for part in ("lib", "sources"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / part))

import undelivered as source

import hub
import kept_messages
import test_cos_mcp


class Undelivered(test_cos_mcp.Base):
    def setUp(self):
        super().setUp()
        self.herdr.labels["t3"] = {"cos": "1", "cos.role": "agent", "cos.initiative": "shop", "cos.hub": "tools"}
        self.herdr.labels["t3"]["cos.pid"] = test_cos_mcp.ALIVE
        self.worker = self.hub(self.home, "t3", agent=True)
        self.manager = self.hub(self.shop, "t2")

    def lose(self, body: str = "No database", title: str = "Stuck"):
        """Send as a hub whose folder nobody else reads."""
        self.worker.spool = hub.Spool(self.home / "elsewhere")
        self.worker.send("shop", body, "escalation", title)

    def said(self, home: Path, memory: dict) -> list[str]:
        found = source.Undelivered()
        found.home = home
        return [f"{signal.level} {signal.text}" for signal in found.poll(memory)]

    def test_a_lost_message_is_a_signal_once_and_read_messages_shows_it(self):
        self.lose()
        memory: dict = {}
        self.assertEqual(self.said(self.shop, memory), [])  # it may still be on its way
        [path] = kept_messages.files(self.home, "im.shop")
        os.utime(path, (time.time() - source.WAIT - 1,) * 2)
        self.assertEqual(self.said(self.shop, memory), ["important escalation from t3: Stuck"])
        self.assertEqual(self.said(self.shop, memory), [])
        self.assertEqual(self.said(self.home, {}), [])  # not the manager's
        shown = self.manager.read_messages()
        self.assertIn("not delivered until now", shown)
        self.assertIn("No database", shown)
        self.assertNotIn("No database", self.manager.read_messages())

    def test_read_first_is_not_delivered_again(self):
        self.worker.send("shop", "No database", "escalation", "Stuck")
        self.assertIn("No database", self.manager.read_messages())
        self.manager.dispatch.run_once()
        self.assertEqual((self.pushed["t2"], self.queued("t2")), ([], []))

    def test_a_delivered_message_leaves_nothing_behind(self):
        self.worker.send("shop", "No database", "escalation", "Stuck")
        self.manager.dispatch.run_once()
        self.assertEqual(len(self.pushed["t2"]), 1)
        self.assertEqual(kept_messages.files(self.home, "im.shop"), [])
        self.assertNotIn("No database", self.manager.read_messages())

    def test_only_messages_without_another_record_are_kept(self):
        self.hub(self.home, "t1").send("shop", "Do it", "task", "Filed in the inbox")
        self.manager.send("t3", "Go on")
        self.assertEqual(kept_messages.files(self.home, "im.shop"), [])
        self.assertEqual(list((self.home / ".signals/undelivered").glob("*")), [])

    def test_a_name_in_a_message_stays_in_its_folder(self):
        (self.home / "keep.json").write_text("{}")
        kept_messages.delivered(self.home, {kept_messages.RECEIPT: "../../../keep.json"})
        self.assertTrue((self.home / "keep.json").exists())


if __name__ == "__main__":
    unittest.main()
