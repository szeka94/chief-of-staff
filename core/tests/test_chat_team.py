"""Claude Code's own messages between the sessions of one team (its SendMessage and Agent tools, and
the <teammate-message> rows they deliver), as the chat's timeline gives them: agents' rows, never the
owner's words. Fixture rows are shaped like a real Claude Code record."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from chat.timeline import Timeline

INCOMING = (
    "Another Claude session sent a message:\n"
    '<teammate-message teammate_id="chat-polish" color="blue" summary="Item 1 done">\n'
    "Rows fade in now.\nTry it.\n</teammate-message>\n\n"
    '<teammate-message teammate_id="pdf-viewer" color="green">\n'
    + json.dumps(
        {
            "type": "idle_notification",
            "from": "pdf-viewer",
            "timestamp": "2026-12-15T17:02:59Z",
            "result": "The viewer works.\n\nDetails here.",
        }
    )
    + "\n</teammate-message>\n\nThis came from another Claude session — not typed by your user."
)


def events(*messages: dict[str, object]) -> list[dict[str, object]]:
    tl = Timeline("claude-code", check_item=lambda _id: None)
    for n, message in enumerate(messages):
        tl.begin(f"k{n}", "")
        tl.message(message)
    return tl.events


class Team(unittest.TestCase):
    def test_a_teammate_row_is_agents_messages_and_a_finished_one_is_folded(self) -> None:
        got = events({"role": "user", "content": INCOMING})
        self.assertEqual([e["type"] for e in got], ["hub_in", "hub_in"])
        first, idle = got
        self.assertEqual(
            {k: first[k] for k in ("via", "from", "kind", "title", "body")},
            {
                "via": "team",
                "from": "chat-polish",
                "kind": "message",
                "title": "Item 1 done",
                "body": "Rows fade in now.\nTry it.",
            },
        )
        self.assertNotIn("fold", first)
        self.assertEqual(
            {k: idle[k] for k in ("from", "kind", "title", "body", "fold")},
            {
                "from": "pdf-viewer",
                "kind": "finished",
                "title": "The viewer works.",
                "body": "The viewer works.\n\nDetails here.",
                "fold": True,
            },
        )

    def test_sendmessage_and_agent_calls_are_out_rows(self) -> None:
        got = events(
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "c1",
                        "name": "Agent",
                        "input": {
                            "name": "chat-polish",
                            "description": "Chat window polish",
                            "prompt": "…",
                            "subagent_type": "general-purpose",
                        },
                    },
                    {
                        "type": "tool_use",
                        "id": "c2",
                        "name": "SendMessage",
                        "input": {
                            "to": "chat-polish",
                            "message": "Go, plan as written.\nMore below.",
                            "type": "message",
                        },
                    },
                    {
                        "type": "tool_use",
                        "id": "c3",
                        "name": "SendMessage",
                        "input": {"to": "chat-polish", "message": {"type": "shutdown_request"}},
                    },
                ],
            },
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": "c1", "is_error": True, "content": "no"}],
            },
        )
        outs = [(e["to"], e["kind"], e["title"], e["body"], e["via"]) for e in got if e["type"] == "hub_out"]
        self.assertEqual(
            outs,
            [
                ("chat-polish", "started", "Chat window polish", "…", "team"),  # its brief
                ("chat-polish", "message", "Go, plan as written.", "More below.", "team"),
                ("chat-polish", "message", "shutdown request", "", "team"),
            ],
        )
        self.assertNotIn("step", [e["type"] for e in got])
        self.assertEqual([e["status"] for e in got if e["type"] == "step_result"], ["error"])

    def test_a_sendmessage_with_a_summary_keeps_the_whole_message_under_it(self) -> None:
        got = events(
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "c1",
                        "name": "SendMessage",
                        "input": {"to": "chat-polish", "summary": "Item 2", "message": "Go on.\nThen stop."},
                    }
                ],
            }
        )
        self.assertEqual([(e["title"], e["body"]) for e in got], [("Item 2", "Go on.\nThen stop.")])

    def test_the_owners_own_words_stay_the_owners(self) -> None:
        got = events({"role": "user", "content": "please look at <teammate-message> handling"})
        self.assertEqual([(e["type"], e.get("via")) for e in got], [("owner", None)])


if __name__ == "__main__":
    unittest.main()
