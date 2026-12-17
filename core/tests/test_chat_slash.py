"""What a thread's agent can run with "/" (chat/slash.py, `chat.py slash`): its harness's commands and
its skills, from the session's own skill list when Claude Code wrote one, else from the skills
folders the harness reads. Made-up skills only."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from chat import slash
from chat.commands import slash as slash_command
from test_chat_read import Home, cli

SKILL = "---\nname: {name}\ndescription: {about}\n---\n\nThe steps.\n"


def write_skill(root: Path, name: str, about: str) -> None:
    (root / name).mkdir(parents=True, exist_ok=True)
    (root / name / "SKILL.md").write_text(SKILL.format(name=name, about=about), encoding="utf-8")


def listing_row(names: list[str], *, initial: bool, about: dict[str, str] | None = None) -> dict:
    """A skill_listing row as Claude Code writes it: names, and a "- name: description" line each."""
    about = about or {}
    content = "\n".join(f"- {n}: {about.get(n, n + ' does things')}" for n in names)
    attachment = {
        "type": "skill_listing",
        "content": content,
        "names": names,
        "skillCount": len(names),
        "isInitial": initial,
        "digests": ["0" * 16] * len(names),
    }
    return {"type": "attachment", "uuid": f"sl-{len(names)}-{initial}", "attachment": attachment}


class Folders(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_descriptions_quoted_plain_or_in_a_block_come_on_one_line(self) -> None:
        skills = self.root / "skills"
        write_skill(skills, "bake", '"Bake the day\'s bread: rye, then wheat."')
        write_skill(skills, "count", "Count the till")
        (skills / "fold").mkdir()
        (skills / "fold" / "SKILL.md").write_text(
            "---\nname: fold\ndescription: >\n  Fold the boxes\n  for Acme.\nother: x\n---\n", encoding="utf-8"
        )
        (skills / "bare").mkdir()
        (skills / "bare" / "SKILL.md").write_text("no frontmatter\n", encoding="utf-8")
        (skills / "loose.md").write_text("not a skill folder\n", encoding="utf-8")
        self.assertEqual(
            slash.folder_skills([skills]),
            {
                "bake": "Bake the day's bread: rye, then wheat.",
                "bare": "",
                "count": "Count the till",
                "fold": "Fold the boxes for Acme.",
            },
        )

    def test_the_first_folder_wins_a_name_and_a_missing_folder_is_nothing(self) -> None:
        first, second = self.root / "a", self.root / "b"
        write_skill(first, "bake", "From the agent's folder")
        write_skill(second, "bake", "From the owner's")
        write_skill(second, "ship", "Ship it")
        self.assertEqual(
            slash.folder_skills([self.root / "none", first, second]),
            {"bake": "From the agent's folder", "ship": "Ship it"},
        )

    def test_a_long_description_is_cut(self) -> None:
        write_skill(self.root, "long", "word " * 100)
        about = slash.folder_skills([self.root])["long"]
        self.assertEqual(len(about), slash.ABOUT_MAX)
        self.assertTrue(about.endswith("…"))


class Session(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.record = Path(tmp.name) / "s.jsonl"

    def write(self, *rows: object) -> None:
        self.record.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows))

    def test_the_last_whole_list_counts_with_what_was_added_after_it(self) -> None:
        self.write(
            listing_row(["old"], initial=True),
            {"type": "user", "message": {"role": "user", "content": "hello"}},
            listing_row(["bake", "acme-tools:ship"], initial=True, about={"bake": "Bake &lt;bread&gt;: rye"}),
            'not json, but "skill_listing" in it',
            listing_row(["count"], initial=False),
        )
        found = slash.session_skills(self.record)
        self.assertEqual(
            found,
            {
                "bake": "Bake <bread>: rye",
                "acme-tools:ship": "acme-tools:ship does things",
                "count": "count does things",
            },
        )

    def test_a_record_without_a_list_or_none_at_all_says_so(self) -> None:
        self.write({"type": "user", "message": {"role": "user", "content": "hello"}})
        self.assertIsNone(slash.session_skills(self.record))
        self.assertIsNone(slash.session_skills(self.record.with_name("gone.jsonl")))

    def test_claude_code_lists_its_commands_then_its_own_skills_then_plugins(self) -> None:
        self.write(listing_row(["zest", "acme-tools:ship", "bake"], initial=True))
        source, listed = slash.listing("claude-code", self.record, [], owner_skills=None)
        self.assertEqual(source, "session")
        names = [c["name"] for c in listed]
        self.assertEqual(names[:7], ["/clear", "/compact", "/model", "/context", "/cost", "/btw", "/add-dir"])
        self.assertEqual(names[7:], ["/bake", "/zest", "/acme-tools:ship"])
        self.assertEqual({c["kind"] for c in listed[7:]}, {"skill"})

    def test_without_a_list_claude_code_reads_the_folders_and_pi_names_skills_its_way(self) -> None:
        self.write({"type": "user", "message": {"role": "user", "content": "hello"}})
        folder, owner = self.record.parent / "agent", self.record.parent / "owner"
        write_skill(folder, "bake", "Bake")
        write_skill(owner, "count", "Count")
        source, claude = slash.listing("claude-code", self.record, [folder], owner_skills=owner)
        self.assertEqual(source, "folders")
        self.assertEqual([c["name"] for c in claude if c["kind"] == "skill"], ["/bake", "/count"])
        source, pi = slash.listing("pi", None, [folder], owner_skills=None)
        self.assertEqual(source, "folders")
        self.assertIn({"name": "/new", "about": "Start a new session (the chat follows it)", "kind": "command"}, pi)
        self.assertEqual([c["name"] for c in pi if c["kind"] == "skill"], ["/skill:bake"])


class Command(Home):
    """`chat.py slash <thread>` in the home of test_chat_read: the manager on Claude Code, shop's
    initiative manager on pi, blog not running."""

    def slash(self, thread: str) -> dict:
        out = io.StringIO()
        with redirect_stdout(out), patch.object(slash_command, "Herdr", self.window_for):
            code = cli.main(["--home", str(self.home), "slash", thread, "--json"])
        self.assertEqual(code, 0, out.getvalue())
        return json.loads(out.getvalue())

    def test_the_manager_gets_the_skills_its_session_was_given(self) -> None:
        with self.claude_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(listing_row(["records", "acme-tools:ship"], initial=True)) + "\n")
        out = self.slash("manager")
        self.assertEqual((out["thread"], out["app"], out["source"]), ("manager", "claude-code", "session"))
        self.assertEqual([c["name"] for c in out["commands"] if c["kind"] == "skill"], ["/records", "/acme-tools:ship"])

    def test_without_a_list_the_manager_gets_the_owners_skills(self) -> None:
        write_skill(self.user / ".claude" / "skills", "count", "Count the till")
        out = self.slash("manager")
        self.assertEqual(out["source"], "folders")
        self.assertEqual([c["name"] for c in out["commands"] if c["kind"] == "skill"], ["/count"])

    def test_an_initiative_manager_on_pi_gets_the_homes_skills_and_the_owners_unless_turned_off(self) -> None:
        write_skill(self.home / ".claude" / "skills", "initiative-manager", "Its procedures")
        write_skill(self.user / ".claude" / "skills", "count", "Count the till")
        out = self.slash("shop")
        self.assertEqual(out["app"], "pi")
        self.assertEqual(
            [c["name"] for c in out["commands"] if c["kind"] == "skill"], ["/skill:count", "/skill:initiative-manager"]
        )
        with (self.home / "manager.toml").open("a", encoding="utf-8") as f:
            f.write("[pi]\nuser_skills = false\n")
        out = self.slash("shop")
        self.assertEqual([c["name"] for c in out["commands"] if c["kind"] == "skill"], ["/skill:initiative-manager"])

    def test_a_thread_that_is_not_running_has_nothing_to_run(self) -> None:
        self.assertEqual(self.slash("blog"), {"thread": "blog", "app": "", "source": "none", "commands": []})


if __name__ == "__main__":
    unittest.main()
