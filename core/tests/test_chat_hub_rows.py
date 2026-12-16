"""The hub's messages in a thread's timeline, both ways: a `send` call is a hub_out row that carries
what was sent (its title and its whole body, cut at BODY_MAX), as a received one is a hub_in row
with its body, so the window draws the two as the same card. Each kind, short and long bodies,
both harnesses' names for the tool. Made-up names only."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from chat.timeline import BODY_MAX, Timeline

KINDS = ("task", "ticket", "report", "escalation", "decision", "question", "fyi")
LONG = "\n".join(f"Step {n}: check the shop's prices." for n in range(1, 40))


def send(app: str, args: dict[str, object]) -> list[dict[str, object]]:
    tl = Timeline(app, check_item=lambda _id: None)
    tl.begin("k0", "2026-12-16T10:00:00Z")
    name = {"claude-code": "mcp__cos__send", "pi": "cos_send"}[app]
    block = (
        {"type": "tool_use", "id": "c1", "name": name, "input": args}
        if app == "claude-code"
        else {"type": "toolCall", "id": "c1", "name": name, "arguments": args}
    )
    tl.message({"role": "assistant", "content": [block]})
    return tl.events


def received(text: str) -> list[dict[str, object]]:
    tl = Timeline("claude-code", check_item=lambda _id: None)
    tl.begin("k0", "")
    tl.message({"role": "user", "content": text})
    return tl.events


class Out(unittest.TestCase):
    def test_each_kind_both_harnesses_short_and_long_carry_their_body(self) -> None:
        for app in ("claude-code", "pi"):
            for kind in KINDS:
                for body in ("Two paragraphs.", LONG):
                    with self.subTest(app=app, kind=kind, long=body is LONG):
                        got = send(app, {"to": "shop", "kind": kind.upper(), "title": "Prices", "body": body})
                        self.assertEqual(
                            [{k: e[k] for k in ("type", "to", "kind", "title", "body")} for e in got],
                            [{"type": "hub_out", "to": "shop", "kind": kind, "title": "Prices", "body": body}],
                        )

    def test_a_body_over_the_limit_is_cut_and_control_characters_go(self) -> None:
        (row,) = send(
            "claude-code", {"to": "blog", "kind": "task", "title": "Draft", "body": "a\x07b\n" + "x" * BODY_MAX}
        )
        self.assertEqual(len(row["body"]), BODY_MAX)
        self.assertTrue(str(row["body"]).startswith("ab\nxxx"))

    def test_no_body_or_not_text_is_an_empty_body(self) -> None:
        for args in ({"to": "blog", "title": "Ping"}, {"to": "blog", "title": "Ping", "body": ["not", "text"]}):
            (row,) = send("pi", args)
            self.assertEqual((row["kind"], row["body"]), ("message", ""))


class In(unittest.TestCase):
    def test_a_received_message_keeps_its_whole_body_the_same_way(self) -> None:
        text = f'<channel source="cos" sender="t2" kind="report">report from t2: Prices done\n\n{LONG}\n</channel>'
        (row,) = received(text)
        self.assertEqual(
            {k: row[k] for k in ("type", "from", "kind", "title", "body")},
            {"type": "hub_in", "from": "t2", "kind": "report", "title": "Prices done", "body": LONG},
        )


if __name__ == "__main__":
    unittest.main()
