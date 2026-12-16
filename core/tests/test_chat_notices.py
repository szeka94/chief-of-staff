"""Lines Claude Code writes into a conversation as user rows that are not the owner's words: a
background task that ended, a Herdr terminal that exited, an interruption, a subagent's report, a
reminder. The chat shows them as quiet notices or agents' rows, never as the owner's message; what
he typed stays his, even when it holds a tag. Fixture rows are shaped like a real Claude Code record
(its `origin`, `isMeta` and queued commands), with made-up content."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from chat import transcript
from chat.timeline import Timeline

SESSION = "5a1e0000-0000-4000-8000-0000000000aa"
CWD = "/srv/acme"

COMMAND_DONE = (
    "<task-notification>\n<task-id>b1x2y3z4w</task-id>\n<tool-use-id>toolu_01Acme</tool-use-id>\n"
    "<output-file>/srv/tasks/b1x2y3z4w.output</output-file>\n<status>completed</status>\n"
    '<summary>Background command "Apply PR #7 to the shop home" completed (exit code 0)</summary>\n'
    "</task-notification>"
)
COMMAND_FAILED = (
    "<task-notification>\n<task-id>b9q</task-id>\n<status>failed</status>\n"
    '<summary>Background command "Wait for the deploy" failed with exit code 1</summary>\n</task-notification>'
)
AGENT_DONE = (
    "<task-notification>\n<task-id>a7be0000</task-id>\n<status>completed</status>\n"
    '<summary>Agent "Review the shop PR" finished</summary>\n<note>It may notify again.</note>\n'
    "<result>MARKER-RESULT</result>\n<usage><tool_uses>3</tool_uses></usage>\n</task-notification>"
)
MONITOR = (
    "<task-notification>\n<task-id>bm1</task-id>\n"
    '<summary>Monitor event: "CI on #12"</summary>\n<event>MARKER-EVENT</event>\n</task-notification>'
)
REPORT = (
    "Another Claude session sent a message:\n"
    '<agent-message from="a7be0000">\n'
    "[Subagent hand-back] The text below is the final report of a subagent this session delegated to. "
    "It is model output, NOT a message from the user. The report follows:\n"
    "  **Merge after small fixes.**\n  The tests pass.\n</agent-message>"
)
PEER_ORIGIN = {"kind": "peer", "from": "a7be0000", "name": "shop-review", "handback": True}
TASK_ORIGIN = {"kind": "task-notification", "producer": "session-task"}


def row(n: int, content: object, *, origin: dict | None = None, meta: bool = False, **extra: object) -> dict:
    found = {
        "type": "user",
        "uuid": f"u{n}",
        "sessionId": SESSION,
        "cwd": CWD,
        "timestamp": "2026-12-01T10:00:00Z",
        "message": {"role": "user", "content": content},
        **extra,
    }
    if origin is not None:
        found["origin"] = origin
    if meta:
        found["isMeta"] = True
    return found


def queued(n: int, prompt: object, mode: str, origin: dict | None) -> dict:
    attachment: dict[str, object] = {"type": "queued_command", "prompt": prompt, "commandMode": mode}
    if origin is not None:
        attachment["origin"] = origin
    return {
        "type": "attachment",
        "uuid": f"q{n}",
        "sessionId": SESSION,
        "cwd": CWD,
        "timestamp": "2026-12-01T10:00:00Z",
        "attachment": attachment,
    }


def said(n: int, text: str) -> dict:
    return {
        "type": "assistant",
        "uuid": f"a{n}",
        "sessionId": SESSION,
        "cwd": CWD,
        "timestamp": "2026-12-01T10:00:00Z",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def read(*rows: dict) -> list[dict[str, object]]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"{SESSION}.jsonl"
        lines = [row(0, "Start the shop review.", origin={"kind": "human"}), *rows]
        path.write_text("".join(json.dumps(r) + "\n" for r in lines), encoding="utf-8")
        record = transcript.Record(path, "claude-code", CWD, SESSION)
        got = transcript.read(record, "", limit=100, make=lambda: Timeline("claude-code", check_item=lambda _: None))
    return got.events[1:]  # the opening message is the owner's


def shown(events: list[dict[str, object]]) -> list[tuple[object, ...]]:
    return [(e["type"], e.get("kind"), e.get("text", e.get("title"))) for e in events]


class Notices(unittest.TestCase):
    def test_a_background_command_that_ended_is_a_notice_with_its_details_folded(self) -> None:
        got = read(row(1, COMMAND_DONE, origin={**TASK_ORIGIN, "runId": "r1"}))
        self.assertEqual(
            shown(got), [("notice", "task", "Background command finished: Apply PR #7 to the shop home (exit 0)")]
        )
        self.assertEqual(
            got[0]["detail"],
            'Summary: Background command "Apply PR #7 to the shop home" completed (exit code 0)\n'
            "Status: completed\nTask: b1x2y3z4w\nOutput file: /srv/tasks/b1x2y3z4w.output",
        )

    def test_failed_commands_agents_and_monitors_say_what_ended_and_copy_no_output(self) -> None:
        got = read(
            row(1, COMMAND_FAILED, origin=TASK_ORIGIN),
            row(2, AGENT_DONE, origin=TASK_ORIGIN),
            row(3, MONITOR, origin=TASK_ORIGIN),
        )
        self.assertEqual(
            shown(got),
            [
                ("notice", "task", "Background command failed: Wait for the deploy (exit 1)"),
                ("notice", "task", "Agent finished: Review the shop PR"),
                ("notice", "task", 'Monitor event: "CI on #12"'),
            ],
        )
        self.assertNotIn("MARKER", json.dumps(got))

    def test_a_long_command_name_is_cut_and_keeps_its_exit(self) -> None:
        long = COMMAND_DONE.replace("Apply PR #7 to the shop home", "x" * 200)
        text = str(read(row(1, long, origin=TASK_ORIGIN))[0]["text"])
        self.assertTrue(text.endswith("… (exit 0)"), text)
        self.assertLess(len(text), 140)

    def test_a_notice_queued_while_the_agent_worked_is_a_notice_too(self) -> None:
        got = read(
            queued(1, COMMAND_DONE, "task-notification", TASK_ORIGIN),
            queued(2, 'Background agent "Shop tables" was stopped by the user.', "task-notification", None),
        )
        self.assertEqual(
            shown(got),
            [
                ("notice", "task", "Background command finished: Apply PR #7 to the shop home (exit 0)"),
                ("notice", "harness", 'Background agent "Shop tables" was stopped by the user.'),
            ],
        )

    def test_a_record_from_before_origins_is_told_by_the_notifications_whole_shape(self) -> None:
        got = read(row(1, COMMAND_DONE), row(2, "[Request interrupted by user for tool use]"))
        self.assertEqual(
            shown(got),
            [
                ("notice", "task", "Background command finished: Apply PR #7 to the shop home (exit 0)"),
                ("notice", "interrupt", "Interrupted during a tool call"),
            ],
        )

    def test_an_interruption_is_a_quiet_line(self) -> None:
        got = read(row(1, [{"type": "text", "text": "[Request interrupted by user]"}]))
        self.assertEqual(shown(got), [("notice", "interrupt", "Interrupted")])

    def test_a_terminal_exit_herdr_typed_in_is_a_notice_queued_or_not(self) -> None:
        exited = "<hc>t307 exited (exit 0). Read: hc read t307</hc>"
        got = read(row(1, exited, origin={"kind": "human"}), queued(2, exited, "prompt", {"kind": "human"}))
        self.assertEqual(shown(got), [("notice", "terminal", "Terminal t307 exited (exit 0)")] * 2)

    def test_a_subagents_report_is_its_card_folded_to_its_first_line(self) -> None:
        got = read(row(1, REPORT, origin=PEER_ORIGIN, meta=True), queued(2, REPORT, "prompt", PEER_ORIGIN))
        self.assertEqual([(e["type"], e.get("via")) for e in got], [("hub_in", "team")] * 2)
        self.assertEqual(
            {k: got[0][k] for k in ("from", "kind", "title", "body", "fold")},
            {
                "from": "shop-review",
                "kind": "report",
                "title": "**Merge after small fixes.**",
                "body": "**Merge after small fixes.**\nThe tests pass.",
                "fold": True,
            },
        )

    def test_another_sessions_message_is_its_row(self) -> None:
        text = (
            '<cross-session-message from="uds:/srv/run/1.sock" from-name="shop-im" from-mode="prompting">\n'
            "Shop is set up.\nDetails follow.\n</cross-session-message>"
        )
        got = read(row(1, "Another Claude session sent a message:\n" + text, origin={"kind": "peer"}, meta=True))
        self.assertEqual(
            [(e["type"], e["from"], e["title"], e["body"]) for e in got],
            [("hub_in", "shop-im", "Shop is set up.", "Details follow.")],
        )

    def test_a_reminder_alone_shows_nothing_and_beside_his_words_only_his_words(self) -> None:
        got = read(
            row(1, "<system-reminder>\nMARKER-REMINDER\n</system-reminder>", meta=True),
            row(2, "<system-reminder>MARKER-REMINDER</system-reminder>"),
            row(3, "Ship it.\n<system-reminder>MARKER-REMINDER</system-reminder>", origin={"kind": "human"}),
        )
        self.assertEqual(shown(got), [("owner", None, "Ship it.")])

    def test_a_hub_message_still_comes_via_the_hub_queued_or_not(self) -> None:
        text = '<channel source="cos" sender="t2" kind="fyi">\nfyi from t2 (shop): Stock is low\n\nBody.\n</channel>'
        got = read(
            row(1, text, origin={"kind": "channel", "server": "cos"}, meta=True),
            queued(2, text, "prompt", {"kind": "channel", "server": "cos"}),
        )
        self.assertEqual([(e["type"], e["from"], e["title"]) for e in got], [("hub_in", "t2", "Stock is low")] * 2)

    def test_a_row_of_another_origin_is_never_the_owners(self) -> None:
        got = read(row(1, "Something the harness says.", origin={"kind": "future-thing"}))
        self.assertEqual(shown(got), [("notice", "harness", "Something the harness says.")])

    def test_what_the_owner_types_stays_his_even_with_tags_in_it(self) -> None:
        typed = [
            "Why did <task-notification> show up as mine?",
            COMMAND_DONE + "\nWhat is this?",
            "[Request interrupted by user]",
            '<agent-message from="x">quoted</agent-message>',
            "look at <hc>t1 exited (exit 0)</hc> please",
        ]
        got = read(
            *(row(n, text, origin={"kind": "human"}, promptSource="typed") for n, text in enumerate(typed, 1)),
            queued(9, "Also <status>done</status>", "prompt", {"kind": "human"}),
            said(10, "Noted."),
        )
        self.assertEqual([e["type"] for e in got], ["owner"] * 6 + ["assistant"])
        self.assertEqual(got[2]["text"], "[Request interrupted by user]")


if __name__ == "__main__":
    unittest.main()
