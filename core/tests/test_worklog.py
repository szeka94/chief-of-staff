"""Exercise the same MCP entry points used by managers and workers."""

from __future__ import annotations

import json

from test_cos_mcp import Base, cos_mcp


class Milestones(Base):
    def setUp(self):
        super().setUp()
        self.manager = self.hub(self.home, "t1")
        self.im = self.hub(self.shop, "t2")
        self.worker = self.hub(self.shop, "t3", agent=True, opened_by="t2")
        self.worker.register()
        self.herdr.labels["t3"]["cos.session"] = "aa"

    def test_worker_updates_and_manager_acknowledgment_survive_reconnect(self):
        key = self.worker.call("progress", {"state": "started", "summary": "Checking build"})
        update = {"id": key, "state": "done", "summary": "Build passed"}
        self.worker.call("progress", update)
        self.worker.call("progress", update)
        self.assertEqual(len(json.loads(self.im.call("progress", {"id": key}))), 2)
        with self.assertRaises(cos_mcp.Refused):
            self.worker.call("progress", {"id": key, "state": "acknowledged", "summary": "seen"})
        again = self.hub(self.shop, "t2")
        again.call("progress", {"id": key, "state": "acknowledged", "summary": "Result checked"})
        self.assertEqual(json.loads(self.manager.call("progress", {}))[0]["state"], "acknowledged")
        with self.assertRaises(cos_mcp.Refused):
            self.worker.call("progress", update)

    def test_replaced_manager_cannot_read_the_new_sessions_history(self):
        self.herdr.labels["t2"]["cos.pid"] = "0"
        with self.assertRaises(cos_mcp.Refused):
            self.im.call("progress", {})

    def test_cross_scope_and_wrong_session_are_refused(self):
        key = self.worker.call("progress", {"state": "working", "summary": "Review"})
        self.herdr.labels["t3"]["cos.session"] = "bb"
        with self.assertRaises(cos_mcp.Refused):
            self.worker.call("progress", {"id": key, "state": "done", "summary": "Wrong worker"})
        with self.assertRaises(cos_mcp.Refused):
            self.im.call("progress", {"initiative": "blog"})
        with self.assertRaises(cos_mcp.Refused):
            self.worker.call("progress", {})
        with self.assertRaises(cos_mcp.Refused):
            self.worker.call("progress", {"state": "blocked", "summary": "Needs a decision"})

