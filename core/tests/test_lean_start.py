"""What a manager's session is sent at its start: everything it needs, nothing it already has."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import instance
from hubtools import context_tool, mailbox_view
from skillstore import context
from test_cos_mcp import ROOT, Base

SPILLS = 50_000  # characters: Claude Code saves a longer tool result to a file
SKILL = "name: initiative-manager"


class LeanStart(Base):
    """A real initiative manager's home, read by a Claude Code session and by others."""

    def setUp(self) -> None:
        super().setUp()
        for name in ("mission", "charter", "playbook", "state"):
            (self.shop / f"{name}.md").write_text(f"private-{name}\n", encoding="utf-8")
        claude = self.shop / ".claude"
        (claude / "agents").mkdir(parents=True)
        (claude / "agents/initiative-manager.md").symlink_to("../../mission.md")
        (claude / "settings.json").write_text(json.dumps({"agent": "initiative-manager"}), encoding="utf-8")
        (claude / "skills").symlink_to(ROOT / ".claude/skills")
        self.here = Path.cwd()
        os.chdir(self.folder)

    def tearDown(self) -> None:
        os.chdir(self.here)  # out of the temporary folder before it goes
        super().tearDown()

    def claude(self):
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "s-1", "MANAGER_HOME": str(self.shop)}):
            return self.hub(self.shop, "t2")

    def test_a_claude_session_gets_its_records_without_what_it_has(self) -> None:
        text = self.claude().call("context", {})
        for name in ("charter", "playbook", "state"):
            self.assertEqual(text.count(f"private-{name}"), 1)
        self.assertNotIn("private-mission", text)
        self.assertNotIn(SKILL, text)
        self.assertIn("your mission (it is your system prompt)", text)
        self.assertIn("load it with the Skill tool if you haven't", text)
        full = self.claude().call("context", {"full": True})
        self.assertIn("private-mission", full)
        self.assertIn(SKILL, full)

    def test_a_session_without_them_gets_the_mission_and_the_skill(self) -> None:
        text = self.hub(self.shop, "t2").call("context", {})  # Codex, pi: no Claude Code session
        self.assertIn("private-mission", text)
        self.assertIn(SKILL, text)

    def test_the_mission_is_left_out_only_when_it_is_the_system_prompt(self) -> None:
        settings = self.shop / ".claude/settings.json"
        for body in ('{"agent": "other"}', "{}", "[]", "not json"):
            settings.write_text(body, encoding="utf-8")
            self.assertIn("private-mission", self.claude().call("context", {}))
        settings.write_text('{"agent": "initiative-manager"}', encoding="utf-8")
        self.assertNotIn("private-mission", self.claude().call("context", {}))
        agent = self.shop / ".claude/agents/initiative-manager.md"
        agent.unlink()
        self.assertIn("private-mission", self.claude().call("context", {}))
        agent.write_text("another prompt", encoding="utf-8")
        self.assertIn("private-mission", self.claude().call("context", {}))

    def test_the_skill_is_sent_when_the_folder_has_another_copy(self) -> None:
        """A manager that runs in a checkout of the framework loads that checkout's skill."""
        other = self.folder / ".claude/skills/initiative-manager"
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("older procedures", encoding="utf-8")
        inside = self.folder / "web"
        inside.mkdir()
        for folder in (self.folder, inside):
            os.chdir(folder)
            self.assertIn(SKILL, self.claude().call("context", {}))

    def test_local_rules_come_without_the_skill_they_extend(self) -> None:
        for name in ("initiative-manager", "records"):
            folder = self.shop / "skills/extend" / name
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"local-{name}", encoding="utf-8")
        replaced = self.shop / "skills/replace/signals"
        replaced.mkdir(parents=True)
        (replaced / "SKILL.md").write_text("local-signals", encoding="utf-8")
        text = self.claude().call("context", {})
        for name in ("initiative-manager", "records", "signals"):
            self.assertIn(f"local-{name}", text)
        self.assertNotIn(SKILL, text)
        self.assertNotIn("name: records", text)

    def test_every_part_fits_in_a_reply_and_nothing_is_lost(self) -> None:
        rows = [f"row {n} " + "é" * 70 for n in range(1500)]
        (self.shop / "state.md").write_text("\n".join(rows), encoding="utf-8")
        for full in (False, True):
            hub, part, seen = self.claude(), 1, []
            while True:
                text = hub.call("context", {"part": part, "full": full})
                self.assertLess(len(text), SPILLS * 0.9)
                seen += re.findall(r"^row (\d+) ", text, re.MULTILINE)
                if "(Part" not in text:
                    break
                self.assertEqual("and full for the rest" in text, full)
                part += 1
            self.assertGreater(part, 1)
            self.assertEqual(seen, [str(n) for n in range(1500)])
        self.assertLess(context_tool.PART, SPILLS * 0.9)

    def test_a_long_state_says_so(self) -> None:
        self.assertNotIn("about one screen:", self.claude().call("context", {}))
        (self.shop / "state.md").write_text("x" * (context.STATE_LIMIT + 1), encoding="utf-8")
        text = self.claude().call("context", {})
        self.assertIn("(This file is 8,001 characters", text)
        self.assertIn("Keep every open item, promise and hold.", text)

    def entry(self, name: str, kind: str = "task", *, age: float = 0) -> Path:
        stamp = time.strftime("%Y-%m-%d-%H%M", time.localtime(self.t[0] - age))
        path = self.shop / "inbox" / f"{stamp}-{name}.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text(
            f"---\nkind: {kind}\ninitiative: shop\ncreated: 2030-01-01T10:00\ntitle: Title {name}\n---\nBody {name}\n",
            encoding="utf-8",
        )
        return path

    def test_new_entries_are_whole_and_earlier_ones_name_their_file(self) -> None:
        new = [self.entry(f"new{n}", age=60 * n) for n in range(1, 8)]
        old = self.entry("old", age=mailbox_view.RECENT + 3600)
        hub = self.claude()
        text = hub.read_messages(limit=20)
        default = hub.read_messages()
        for n, path in enumerate(new, 1):  # past the default limit a new one is still named
            self.assertIn(f"Body new{n}", text)
            self.assertIn(f"Body new{n}" if n <= 5 else f"- NEW task: Title new{n} → {path}", default)
        self.assertNotIn("Body old", text)
        self.assertIn(f"- task: Title old → {old}", text)
        self.assertIn("Body old", hub.read_messages(limit=20, whole=True))

    def test_a_delivered_entry_is_a_line(self) -> None:
        path = self.entry("sent")
        hub = self.claude()
        self.assertIn("Body sent", hub.read_messages())
        self.spool.mark(f"delivered:{path.resolve()}")
        self.assertTrue(instance.delivered(path))
        text = hub.read_messages()
        self.assertNotIn("Body sent", text)
        self.assertIn(f"- task: Title sent → {path}", text)

    def test_an_entry_the_watch_passed_on_is_a_line_after_the_machine_restarts(self) -> None:
        """The hub's delivery notes are in the runtime folder, which a restart empties."""
        path = self.entry("signalled")
        state = {"sources": {"initiative_inbox": {"memory": {"seen": [path.name]}}}}
        folder = self.shop / ".signals"
        folder.mkdir(exist_ok=True)
        (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
        text = self.claude().read_messages()
        self.assertNotIn("Body signalled", text)
        self.assertIn(f"- task: Title signalled → {path}", text)
        (folder / "state.json").write_text("not json", encoding="utf-8")
        self.assertIn("Body signalled", self.claude().read_messages())

    def test_the_manager_gets_decisions_whole_and_reports_as_lines(self) -> None:
        im, manager = self.shop / "outbox", self.hub(self.home, "t1")
        decision = instance.write_entry(im, "decision", "shop", "Price", "Recommend A.")
        report = instance.write_entry(im, "report", "shop", "Quiet", "Details.")
        text = manager.read_messages()
        self.assertIn("Recommend A.", text)
        self.assertIn(f"- report: Quiet → {report}", text)
        self.assertNotIn("Details.", text)
        state = {"sources": {"initiative_reports": {"memory": {"shop": {"seen": [decision.name]}}}}}
        (self.home / ".signals").mkdir(exist_ok=True)
        (self.home / ".signals/state.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertIn(f"- decision: Price → {decision}", manager.read_messages())

    def test_newest_first_goes_by_time_not_by_name(self) -> None:
        dated = self.entry("dated", age=60)
        undated = dated.with_name("space-tools.news.md")
        undated.write_text("A note", encoding="utf-8")
        week = self.t[0] - 7 * 24 * 3600
        os.utime(undated, (week, week))
        self.assertEqual(mailbox_view.entries([dated.parent]), [dated, undated])
        self.assertIn(f"- note: space-tools.news → {undated}", self.claude().read_messages())
