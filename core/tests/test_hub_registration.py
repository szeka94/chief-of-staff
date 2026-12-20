"""One Codex terminal may open overlapping stdio servers for its COS tools."""

from __future__ import annotations

import os
from unittest import mock

from test_cos_mcp import Base, hub


class Registration(Base):
    def test_second_tools_connection_cannot_detach_the_live_manager(self) -> None:
        first = self.hub(self.shop, "t2", channel=False)
        first.register()
        self.herdr.label("t2", {"cos.session": "bound-by-launcher"})
        original = self.herdr.labels_of("t2")
        with mock.patch.object(os, "getpid", return_value=os.getpid() + 1):
            second = self.hub(self.shop, "t2", channel=False)
            second.register()
            self.assertEqual(self.herdr.labels_of("t2"), original)
            second.unregister()
        self.assertEqual(self.herdr.labels_of("t2"), original)
        first.unregister()
        self.assertFalse(self.herdr.labels_of("t2"))

    def test_old_server_cannot_unregister_a_replacement(self) -> None:
        first = self.hub(self.shop, "t2", channel=False)
        first.register()
        self.herdr.label("t2", {"cos.pid": "123", "cos.session": "new"})
        first.unregister()
        self.assertEqual(self.herdr.labels_of("t2")["cos.session"], "new")

    def test_old_server_cannot_rebind_the_new_session(self) -> None:
        first = self.hub(self.shop, "t2")
        first.register()
        self.herdr.label("t2", {"cos.pid": "123", "cos.session": "new"})
        with mock.patch.object(hub, "read_session", return_value="previous"):
            first.refresh_session()
        self.assertEqual(self.herdr.labels_of("t2")["cos.session"], "new")

    def test_dead_registration_does_not_bind_an_unrelated_transcript(self) -> None:
        self.herdr.label("t2", {"cos.hub": "tools", "cos.pid": "999999", "cos.session": "stale"})
        with mock.patch.object(hub, "pid_alive", return_value=False):
            self.hub(self.shop, "t2", channel=False).register()
        self.assertEqual(self.herdr.labels_of("t2")["cos.pid"], str(os.getpid()))
        self.assertNotIn("cos.session", self.herdr.labels_of("t2"))
