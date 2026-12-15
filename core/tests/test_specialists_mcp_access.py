"""MCP binding and read ceilings without a running server."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from specialists import mcp_access
from specialists.manifest import McpSlot


class McpAccessTest(unittest.TestCase):
    def test_bind_and_rewrite(self):
        slots = {"notes": McpSlot(True, "read", ("list", "get__entry")), "cards": McpSlot(False, "all", ())}
        bound = mcp_access.bind(slots, {"notes": "notes__shop", "cards": "cards-shop"})
        self.assertEqual(
            mcp_access.rule_patterns("mcp__notes__shop__get__entry", ("notes", "notes__shop")),
            ("notes__shop", "get__entry"),
        )
        self.assertEqual(
            mcp_access.rewrite("mcp__*__*", tuple(slots), bound, positive=True),
            ("mcp__notes__shop__list", "mcp__notes__shop__get__entry", "mcp__cards-shop__*"),
        )
        self.assertEqual(
            mcp_access.rewrite("mcp__notes__send_*", tuple(slots), bound, positive=False), ("mcp__notes__shop__send_*",)
        )
        partial = mcp_access.bind(slots, {"notes": "notes__shop"})
        self.assertEqual(mcp_access.rewrite("mcp__cards__*", tuple(slots), partial, positive=True), ())
        with self.assertRaisesRegex(ValueError, "unknown slot"):
            mcp_access.rewrite("mcp__blog__*", tuple(slots), partial, positive=True)

    def test_wildcard_slot_with_double_underscores(self):
        slots = {"notes": McpSlot(False, "all", ()), "team__notes": McpSlot(True, "all", ())}
        bound = mcp_access.bind(slots, {"notes": "notes-shop", "team__notes": "notes-blog"})
        self.assertEqual(
            mcp_access.rewrite("mcp__*__notes__send_*", tuple(slots), bound, positive=False),
            ("mcp__notes-blog__send_*",),
        )

    def test_refuses_bad_bindings_and_access(self):
        slots = {"notes": McpSlot(True, "read", ("list",)), "cards": McpSlot(False, "all", ())}
        for binding, reason in (
            ({}, "needs a binding"),
            ({"extra": "shop"}, "unknown MCP slot"),
            ({"notes": "*"}, "invalid MCP server"),
            ({"notes": "shop", "cards": "shop"}, "distinct, unambiguous"),
            ({"cards": "shop", "notes": "shop__notes"}, "distinct, unambiguous"),
            ({"cards": "shop_notes", "notes": "shop"}, "distinct, unambiguous"),
            ({"cards": "mcp__shop", "notes": "shop"}, "distinct, unambiguous"),
        ):
            with self.subTest(binding=binding), self.assertRaisesRegex(ValueError, reason):
                mcp_access.bind(slots, binding)
        for slot in (McpSlot(True, "read", ("get_*",)), McpSlot(True, "all", ("list",))):
            with self.assertRaisesRegex(ValueError, "exact tool names"):
                mcp_access.bind({"notes": slot}, {"notes": "shop"})
