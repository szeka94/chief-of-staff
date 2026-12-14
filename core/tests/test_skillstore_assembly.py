"""Build assemblies with an isolated install, framework and hub folder."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from skillstore.assembly import LaunchFiles, Session, assemble
from skillstore.provider import Refused, Skill
from specialists import store


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.home, self.root, self.hub = (base / name for name in ("home", "root", "hub"))
        self.config = self.root / "core" / "skill-sets.toml"
        self.config.parent.mkdir(parents=True)
        self.config.write_text('agent = ["review"]\n', encoding="utf-8")
        self.review = self.root / ".claude/skills/review"
        self.review.mkdir(parents=True)
        (self.review / "SKILL.md").write_text("Review the brief.\n", encoding="utf-8")
        (self.review / "check.txt").write_text("Check the title.\n", encoding="utf-8")
        self.mission = base / "mission.md"
        self.mission.write_text("Read the brief.\n", encoding="utf-8")

    def test_rebuild_links_and_removes_stale_files(self):
        session = Session(self.home, "agent", "shop")
        assembly = assemble(session, self.root, "shop--review", self.hub, files=LaunchFiles(mission=self.mission))
        folder = self.hub / "assembly/shop--review"
        self.assertEqual(assembly.folder, folder)
        link = folder / ".claude/skills/review"
        self.assertEqual(link.readlink(), self.review)
        self.assertEqual((link / "check.txt").read_text(), "Check the title.\n")
        self.assertEqual(
            json.loads((folder / "manifest.json").read_text())["skills"],
            [
                {"name": "review", "path": str(self.review), "source": "core"},
            ],
        )
        self.assertEqual(assembly.flags, (f"--add-dir={folder}",))
        self.assertIn("name: agent", (folder / ".claude/agents/agent.md").read_text())
        self.assertEqual(json.loads((folder / "settings.json").read_text()), {"agent": "agent"})
        self.config.write_text("agent = []\n", encoding="utf-8")
        self.assertEqual(assemble(session, self.root, "shop--review", self.hub), assembly)
        self.assertFalse(link.exists())
        self.assertFalse((folder / ".claude/agents").exists())
        self.assertTrue((self.review / "SKILL.md").exists())
        self.assertEqual(json.loads((folder / "mcp.json").read_text()), {"mcpServers": {}})

    def test_specialist_files_explain_the_session(self):
        session = Session(self.home, "specialist", specialist="card", harness="pi", user_home=self.home)
        ref = store.HomeRef.owner()
        job = store.job_dir(self.home, ref, "card", "draft")
        settings = {"env": {"COS_JOB": str(job)}, "permissions": {"deny": ["Write"]}}
        servers = {"shop": {"command": "shop-tools"}}
        files = LaunchFiles(self.mission, job, settings, servers, {"stamp": "interface missing"})
        with patch(
            "skillstore.assembly.skills_for", return_value=[Skill("review", self.review, "class:card")]
        ) as select:
            folder, flags = assemble(session, self.root, "owner--draft", self.hub, files=files)
        select.assert_called_once_with(
            "specialist", self.home, "card", initiative="", root=self.root, user_home=self.home
        )
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(json.loads((folder / "mcp.json").read_text()), {"mcpServers": servers})
        self.assertEqual(json.loads((folder / "settings.json").read_text()), {"agent": "card", **settings})
        agent = (folder / ".claude/agents/card.md").read_text()
        self.assertIn("Read the brief.\n", agent)
        for label, path in {
            "Interface": store.interface_dir(self.home, ref, "card"),
            "Memory": store.memory_dir(self.home, ref, "card"),
            "Job": job,
        }.items():
            self.assertIn(f"{label}: `{path}`\n", agent)
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(manifest["session"]["harness"], "pi")
        self.assertEqual(manifest["skills"][0]["source"], "class:card")
        self.assertEqual(manifest["refused"], files.refused)
        self.assertEqual(manifest["flags"], list(flags))
        self.assertNotIn("agent", settings)

    def test_unavailable_specialist_writes_nothing(self):
        with self.assertRaises(Refused):
            assemble(Session(self.home, "specialist", "blog", "card"), self.root, "blog--draft", self.hub)
        self.assertFalse(self.hub.exists())

    def test_failed_preparation_preserves_previous_assembly(self):
        session = Session(self.home, "agent", "shop")
        original = assemble(session, self.root, "shop--review", self.hub)
        with self.assertRaises(FileNotFoundError):
            assemble(session, self.root, "shop--review", self.hub, files=LaunchFiles(mission=self.home / "missing"))
        self.assertEqual(list(original.folder.parent.iterdir()), [original.folder])
        self.assertEqual((original.folder / ".claude/skills/review").readlink(), self.review)

    def test_invalid_paths_do_not_escape_the_hub(self):
        session = Session(self.home, "agent", "shop")
        for key in ("blog--review", "shop--", "shop--../review", "shop--/../../review"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "assembly key"):
                assemble(session, self.root, key, self.hub)
        with self.assertRaisesRegex(ValueError, "absolute hub"):
            assemble(session, self.root, "shop--review", Path("hub"))
        self.home.mkdir()
        self.hub.mkdir()
        target = self.hub / "assembly"
        target.symlink_to(self.home, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "must not be a link"):
            assemble(session, self.root, "shop--review", self.hub)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_refuses_a_skill_name_that_can_replace_the_links_folder(self):
        session = Session(self.home, "agent", "shop")
        with (
            patch("skillstore.assembly.skills_for", return_value=[Skill("..", self.review, "core")]),
            self.assertRaisesRegex(ValueError, "invalid skill name"),
        ):
            assemble(session, self.root, "shop--review", self.hub)
