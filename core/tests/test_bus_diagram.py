"""Diagrams expose every branch, including outcomes without a destination."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.diagram import mermaid, outline
from bus.tree import Drop, Keep, Pick, Raise, Route, Rule


class DiagramTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Pick(
            "initiative",
            lambda _: "shop",
            {
                "shop": Rule("routine", lambda _: True, Drop("routine"), Route(("im.shop", "manager"), ("im.blog",))),
                "blog": Rule("review", lambda _: True, Raise("review")),
                "acme": Keep(),
            },
            unsure=None,
        )

    def test_outline(self) -> None:
        self.assertEqual(
            outline(self.root).splitlines(),
            [
                "Pick initiative",
                "  shop: Rule routine",
                "    yes: Drop: routine",
                "    no: Route: im.shop → manager; FYI: im.blog",
                "  blog: Rule review",
                "    yes: Raise: review",
                "    no: UNSURE",
                "  acme: Keep",
                "  unsure: no branch",
            ],
        )

    def test_mermaid(self) -> None:
        lines = mermaid(self.root).splitlines()
        self.assertEqual(lines[0], "graph TD")
        captions = (
            "Pick initiative",
            "Rule routine",
            "Drop: routine",
            "Route:",
            "Rule review",
            "Raise: review",
            "UNSURE",
            "Keep",
            "no branch",
        )
        nodes = [line for line in lines if '["' in line]
        self.assertEqual(len(nodes), len(captions))
        for ident, (line, text) in enumerate(zip(nodes, captions)):
            self.assertTrue(line.startswith(f'  n{ident}["{text}'))
        self.assertEqual(
            [line for line in lines if "-->" in line],
            [
                '  n0 -->|"shop"| n1',
                '  n1 -->|"yes"| n2',
                '  n1 -->|"no"| n3',
                '  n0 -->|"blog"| n4',
                '  n4 -->|"yes"| n5',
                '  n4 -->|"no"| n6',
                '  n0 -->|"acme"| n7',
                '  n0 -->|"unsure"| n8',
            ],
        )

    def test_mermaid_escapes_captions(self) -> None:
        self.assertIn('n0["Drop: #34;routine#34;#10;check"]', mermaid(Drop('"routine"\ncheck')))

    def test_lookup_and_model_edges(self) -> None:
        from bus.tree import Lookup, Model, ModelAnswer

        model = Model("review", lambda _: ModelAnswer("yes", 1), 0.8, {"yes": Keep()})
        root = Lookup("books", "in_books", {"shop": model}, unsure=None)
        self.assertEqual(
            outline(root).splitlines(),
            ["Lookup books", "  shop: Model review", "    yes: Keep", "    unsure: UNSURE", "  unsure: no branch"],
        )
        graph = mermaid(root)
        for text in ('["Lookup books"]', '["Model review"]', '-->|"shop"|', '-->|"yes"|', '-->|"unsure"|'):
            self.assertIn(text, graph)
