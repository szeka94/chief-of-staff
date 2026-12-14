"""Listener addresses and session eligibility."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus import listeners


class ListenersTest(unittest.TestCase):
    def test_spellings_and_parts(self):
        for name, parts in (
            (listeners.MANAGER, listeners.ParsedListener("manager")),
            (listeners.im("shop"), listeners.ParsedListener("im", initiative="shop")),
            (listeners.specialist("shop", "orders"), listeners.ParsedListener("specialist", "shop", "orders")),
            (listeners.agent("session-1"), listeners.ParsedListener("agent", session_id="session-1")),
        ):
            with self.subTest(name=name):
                self.assertTrue(listeners.is_valid(name))
                self.assertEqual(listeners.parse(name), parts)

    def test_rejects_traversal_and_bad_parts(self):
        for name in (listeners.OWNER, "", "im.", "manager.shop", "agent.a.b", "im../shop", "specialist.shop.☃"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.assertFalse(listeners.is_valid(name))
                listeners.parse(name)
        with self.assertRaises(ValueError):
            listeners.agent("../shop")

    def test_branch_owner(self):
        known = {"im.shop", "manager"}
        self.assertEqual(listeners.branch_owner(("shop", "orders"), known), ("im.shop", "manager"))
        self.assertEqual(listeners.branch_owner(("acme",), known), ("manager",))
        self.assertEqual(listeners.branch_owner((), known), ("manager",))

    def test_session_mapping(self):
        identity = listeners.SessionIdentity
        for item, name in (
            (identity("manager"), "manager"),
            (identity("initiative-manager", "shop"), "im.shop"),
            (identity("agent", "shop", "orders"), "specialist.shop.orders"),
            (identity("specialist", "shop", "orders"), "specialist.shop.orders"),
            (identity("agent", "shop"), None),
            (identity("agent", "shop", "orders", opened_by="im.shop"), None),
            (identity("specialist", "shop", "orders", job="job-1"), None),
            (identity("manager", own_home=False), None),
            (identity("initiative-manager", "../shop"), None),
        ):
            with self.subTest(item=item):
                self.assertEqual(listeners.session_listener(item), name)
        self.assertIsNone(listeners.session_listener(identity("specialist", "shop", "orders"), {"manager"}))
