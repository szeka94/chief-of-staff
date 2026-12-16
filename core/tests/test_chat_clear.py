"""/clear (and /resume) in a Claude Code session the hub serves.

They start a new conversation without restarting the hub's MCP server, whose CLAUDE_CODE_SESSION_ID
stays the old one. The SessionStart hook (core/bin/cos-session.py) records the new id; the hub
moves its cos.session label and its own idea of the session there, so the chat and `restart`
follow. A slash command is recorded as a row of tags, not the owner's words: the chat shows it as a
quiet notice that names the command, which settles the message the window sent. Fixture rows are
shaped like a real Claude Code record, with made-up content.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from chat import transcript
from chat.timeline import CLEARED, Timeline, command_notice
from test_cos import ROOT, Base
from test_cos_mcp import cos_mcp, hub

OLD = "5a1e0000-0000-4000-8000-0000000000a1"
NEW = "5a1e0000-0000-4000-8000-0000000000b2"
LATER = "5a1e0000-0000-4000-8000-0000000000c3"
CWD = "/srv/acme"
CAVEAT = (
    "<local-command-caveat>The command below was run directly in Claude Code, not sent to you as a "
    "request, and its output goes straight to the user.</local-command-caveat>"
)


def command(name: str, args: str = "", *, skill: bool = False) -> str:
    """A command row's text as Claude Code writes it: a built-in's tags first, a skill's message first."""
    if skill:
        return f"<command-message>{name}</command-message>\n<command-name>/{name}</command-name>\n" + (
            f"<command-args>{args}</command-args>" if args else ""
        )
    return (
        f"<command-name>/{name}</command-name>\n            <command-message>{name}</command-message>\n"
        f"            <command-args>{args}</command-args>"
    )


def row(n: int, session: str, content: object, **extra: object) -> dict:
    return {
        "type": "user",
        "uuid": f"u{n}",
        "sessionId": session,
        "cwd": CWD,
        "timestamp": "2026-12-01T10:00:00Z",
        "message": {"role": "user", "content": content},
        **extra,
    }


def said(n: int, session: str, text: str) -> dict:
    return {
        "type": "assistant",
        "uuid": f"a{n}",
        "sessionId": session,
        "cwd": CWD,
        "timestamp": "2026-12-01T10:00:01Z",
        "message": {"role": "assistant", "content": [{"type": "text", "text": text}]},
    }


def read(folder: Path, session: str, rows: list[dict], after: str = "") -> transcript.Read:
    path = folder / f"{session}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    record = transcript.Record(path, "claude-code", CWD, session)
    return transcript.read(record, after, limit=100, make=lambda: Timeline("claude-code", check_item=lambda _: None))


def shown(events: list[dict[str, object]]) -> list[tuple[object, ...]]:
    return [(e["type"], e.get("kind"), e.get("text"), e.get("command")) for e in events]


class CommandRows(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_a_command_is_a_quiet_notice_that_names_it(self) -> None:
        got = read(
            self.folder,
            OLD,
            [
                row(0, OLD, "Check the shop.", origin={"kind": "human"}),
                row(1, OLD, CAVEAT, isMeta=True),
                row(2, OLD, command("model")),
                row(3, OLD, "<local-command-stdout>Set model to Acme Large</local-command-stdout>"),
                row(4, OLD, command("review-shop", "PR 12 base=main", skill=True)),
                said(5, OLD, "Reviewing."),
            ],
        ).events
        self.assertEqual(
            shown(got),
            [
                ("owner", None, "Check the shop.", None),
                ("notice", "command", "Ran /model", "/model"),
                ("notice", "command", "Ran /review-shop PR 12 base=main", "/review-shop"),
                ("assistant", None, "Reviewing.", None),
            ],
        )

    def test_a_cleared_conversation_opens_with_one_notice(self) -> None:
        old = read(self.folder, OLD, [row(0, OLD, "Check the shop.", origin={"kind": "human"}), said(1, OLD, "Done.")])
        new = read(self.folder, NEW, [row(0, NEW, CAVEAT, isMeta=True), row(1, NEW, command("clear"))], old.cursor)
        self.assertTrue(new.reset)
        self.assertEqual(shown(new.events), [("notice", "command", CLEARED, "/clear")])  # no "new session" too
        self.assertTrue(new.cursor.startswith(f"cc.{NEW}."))

    def test_another_new_session_still_says_so(self) -> None:
        old = read(self.folder, OLD, [row(0, OLD, "Check the shop.", origin={"kind": "human"})])
        new = read(self.folder, NEW, [row(0, NEW, "Back again.", origin={"kind": "human"})], old.cursor)
        self.assertEqual([e["text"] for e in new.events], [transcript.NEW_SESSION, "Back again."])

    def test_words_around_the_tags_stay_the_owners(self) -> None:
        for text in ("Why did " + command("clear") + " happen?", "<command-args>x</command-args>", "/clear"):
            with self.subTest(text=text):
                self.assertIsNone(command_notice(text))
        got = read(
            self.folder,
            OLD,
            [
                row(0, OLD, "Start.", origin={"kind": "human"}),
                row(1, OLD, "What does " + command("clear") + " do?", origin={"kind": "human"}),
            ],
        ).events
        self.assertEqual([e["type"] for e in got], ["owner", "owner"])

    def test_a_command_row_of_another_origin_settles_nothing(self) -> None:
        got = read(
            self.folder,
            OLD,
            [
                row(0, OLD, "Start.", origin={"kind": "human"}),
                row(1, OLD, command("model"), origin={"kind": "task-notification"}),
            ],
        ).events
        self.assertEqual(shown(got), [("owner", None, "Start.", None)])


class HubFollows(Base):
    """The hub of a Claude Code session in terminal t1, whose hook writes into the spool."""

    def setUp(self) -> None:
        super().setUp()
        self.spool = Path(self.tmp.name) / "hub"
        self.manager_toml()
        self.herdr.add_space("shop", "manager", "term")
        self.term = "t1"
        env = mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": OLD})
        env.start()
        self.addCleanup(env.stop)

    def mcp(self):
        return cos_mcp.Hub.session(self.home, False, me=self.term, herdr=self.herdr, spool=hub.Spool(self.spool))

    def label(self) -> str:
        return self.herdr.labels_of(self.term).get("cos.session", "")

    def test_a_clear_moves_the_label_and_the_hubs_own_session(self) -> None:
        h = self.mcp()
        h.register()
        self.assertEqual(self.label(), OLD)
        hub.save_session(self.spool, self.term, NEW, hub.CLAUDE_SESSIONS)  # the hook, on /clear
        server = cos_mcp.Server(h, out=io.StringIO())
        server.watch(mock.Mock(**{"wait.side_effect": [False, True]}))
        self.assertEqual(self.label(), NEW)
        self.assertEqual(h.claude_session, NEW)  # what verifies its Attention items and grants
        self.assertEqual(h._session_id(), NEW)  # what its messages are sent as
        hub.save_session(self.spool, self.term, LATER, hub.CLAUDE_SESSIONS)  # and /resume after it
        h.refresh_session()
        self.assertEqual((self.label(), h.claude_session), (LATER, LATER))

    def test_a_compaction_or_the_start_writes_the_same_id_and_changes_nothing(self) -> None:
        h = self.mcp()
        h.register()
        self.herdr.calls.clear()
        hub.save_session(self.spool, self.term, OLD, hub.CLAUDE_SESSIONS)
        h.refresh_session()
        self.assertEqual(self.label(), OLD)
        self.assertEqual([c for c, _ in self.herdr.calls if c == "label"], [])

    def test_an_earlier_sessions_record_in_the_terminal_is_dropped_at_start(self) -> None:
        hub.save_session(self.spool, self.term, LATER, hub.CLAUDE_SESSIONS)
        h = self.mcp()
        h.register()
        h.refresh_session()
        self.assertEqual(self.label(), OLD)
        self.assertEqual(hub.read_session(self.spool, self.term, hub.CLAUDE_SESSIONS), "")

    def test_its_own_record_is_kept_at_start_and_dropped_at_the_end(self) -> None:
        hub.save_session(self.spool, self.term, OLD, hub.CLAUDE_SESSIONS)  # the hook ran first
        h = self.mcp()
        h.register()
        self.assertEqual(hub.read_session(self.spool, self.term, hub.CLAUDE_SESSIONS), OLD)
        h.unregister()
        self.assertEqual(hub.read_session(self.spool, self.term, hub.CLAUDE_SESSIONS), "")

    def test_a_bad_record_is_ignored(self) -> None:
        h = self.mcp()
        h.register()
        folder = self.spool / hub.CLAUDE_SESSIONS
        for data in (b"", b"not a uuid\n", b"\xff", (NEW + "\n" + LATER).encode()):
            with self.subTest(data=data):
                folder.mkdir(parents=True, exist_ok=True)
                (folder / self.term).write_bytes(data)
                h.refresh_session()
                self.assertEqual(self.label(), OLD)

    def test_save_refuses_what_isnt_an_id_or_a_terminal(self) -> None:
        self.assertFalse(hub.save_session(self.spool, "../t1", NEW))
        self.assertFalse(hub.save_session(self.spool, self.term, "s-1; rm -rf /srv"))
        self.assertFalse((self.spool / hub.CLAUDE_SESSIONS).exists())


SCRIPT = ROOT / "core" / "bin" / "cos-session.py"


class Hook(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()

    def run_hook(self, stdin: str, **env: str) -> subprocess.CompletedProcess:
        base = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.root), "XDG_RUNTIME_DIR": str(self.root / "run")}
        return subprocess.run(
            [sys.executable, str(SCRIPT), "hook", "--home", str(self.home)],
            input=stdin,
            capture_output=True,
            text=True,
            env={**base, **env},
            timeout=30,
            check=False,
        )

    def test_it_records_the_session_for_its_terminal_and_prints_nothing(self) -> None:
        got = self.run_hook(json.dumps({"session_id": NEW, "source": "clear"}), HC_TERMINAL_ID="t7")
        self.assertEqual((got.returncode, got.stdout), (0, ""))  # a SessionStart hook's stdout goes to the model
        self.assertEqual(hub.read_session(self.root / "run" / "cos-hub", "t7", hub.CLAUDE_SESSIONS), NEW)

    def test_outside_a_herdr_terminal_or_with_bad_input_it_does_nothing(self) -> None:
        for stdin, env in (
            (json.dumps({"session_id": NEW}), {}),
            ("not json", {"HC_TERMINAL_ID": "t7"}),
            (json.dumps({"session_id": "nope"}), {"HC_TERMINAL_ID": "t7"}),
            (json.dumps([NEW]), {"HC_TERMINAL_ID": "t7"}),
        ):
            with self.subTest(stdin=stdin, env=env):
                got = self.run_hook(stdin, **env)
                self.assertEqual((got.returncode, got.stdout), (0, ""))
        self.assertFalse((self.root / "run" / "cos-hub" / hub.CLAUDE_SESSIONS / "t7").exists())


class Wiring(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        (self.home / ".claude").mkdir(parents=True)
        shop = self.home / "initiatives" / "shop"
        (shop / ".claude").mkdir(parents=True)
        (shop / "manager.toml").write_text('[instance]\nkind = "initiative"\ninitiative = "shop"\n', encoding="utf-8")
        compact = {"matcher": "compact", "hooks": [{"type": "command", "command": "echo compacted"}]}
        for path in (self.home / ".claude" / "settings.json", shop / ".claude" / "settings.json"):
            path.write_text(
                json.dumps({"permissions": {"allow": ["Read"]}, "hooks": {"SessionStart": [compact]}}), encoding="utf-8"
            )
        self.shop = shop

    def wire(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), "wire", "--home", str(self.home), *extra],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def test_wire_adds_the_hook_once_to_the_manager_and_each_initiative_manager(self) -> None:
        self.assertEqual(self.wire("--check").returncode, 1)
        self.assertEqual(self.wire().returncode, 0)
        self.assertEqual(self.wire("--check").returncode, 0)
        self.wire()
        for path, home in (
            (self.home / ".claude" / "settings.json", "$CLAUDE_PROJECT_DIR"),
            (self.shop / ".claude" / "settings.json", str(self.shop)),
        ):
            data = json.loads(path.read_text(encoding="utf-8"))
            starts = data["hooks"]["SessionStart"]
            self.assertEqual(starts[0]["matcher"], "compact")  # what was there stays
            self.assertEqual(data["permissions"], {"allow": ["Read"]})
            ours = [e for e in starts if "cos-session.py" in json.dumps(e)]
            self.assertEqual(len(ours), 1)
            self.assertNotIn("matcher", ours[0])  # every source: start, clear, resume
            self.assertIn(f'hook --home "{home}"', ours[0]["hooks"][0]["command"])
            self.assertTrue(path.with_name("settings.json.bak-session").is_file())

    def test_new_homes_get_it_from_the_templates_and_the_migration_wires_old_ones(self) -> None:
        for name in ("settings.json", "initiative-settings.json"):
            starts = json.loads((ROOT / "core" / "templates" / name).read_text(encoding="utf-8"))["hooks"][
                "SessionStart"
            ]
            ours = [e for e in starts if "cos-session.py" in json.dumps(e)]
            self.assertEqual(len(ours), 1, name)
            self.assertNotIn("matcher", ours[0])
        step = (ROOT / "core" / "migrations" / "0.1.0-session-follow.toml").read_text(encoding="utf-8")
        self.assertIn("cos-session.py wire --home .", step)


if __name__ == "__main__":
    unittest.main()
