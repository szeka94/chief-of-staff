"""One Codex terminal may open overlapping stdio servers for its COS tools."""

from __future__ import annotations

import os
from unittest import mock

from test_cos_mcp import Base, hub
from usage import ledger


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

    def test_each_conversation_is_kept_in_the_usage_ledger(self) -> None:
        first, second = "aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002"
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": first}):
            h = self.hub(self.shop, "t2")
        h.register()
        hub.save_session(self.spool.root, "t2", second)
        h.refresh_session()
        kept = ledger.read(self.home)
        self.assertEqual(kept[first]["role"], hub.INITIATIVE_MANAGER)
        self.assertEqual(kept[first]["initiative"], "shop")
        self.assertEqual((kept[second]["terminal"], kept[second]["harness"]), ("t2", "claude-code"))
        h.unregister()
