"""A Codex worker gets the skills Claude Code has in the same folder."""

from __future__ import annotations

import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import codex_skills


class Skills(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.user, self.folder, self.home = root / "user", root / "tree", root / "codex"
        for path in (self.user, self.folder, self.home):
            path.mkdir()

    def skill(self, root: Path, name: str, text: str = "x") -> Path:
        path = root / name / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text(text)
        return path

    def fill(self) -> dict[str, str]:
        codex_skills.fill(self.home, self.folder, self.user)
        files = [p for top in (self.home / "skills").iterdir() for p in top.rglob("SKILL.md")]
        return {str(p.relative_to(self.home / "skills")): p.read_text() for p in files}

    def test_the_projects_are_copied_and_the_users_linked(self):
        self.skill(self.folder / ".claude/skills", "ship", "project")
        self.skill(self.folder / ".claude/skills", "pm", "project")
        self.skill(self.user / "dotfiles/skills", "pm", "user")
        (self.user / ".claude").mkdir()
        (self.user / ".claude/skills").symlink_to(self.user / "dotfiles/skills")
        want = {"project/ship/SKILL.md": "project", "personal/pm/SKILL.md": "user"}
        self.assertEqual(self.fill(), want)
        self.skill(self.folder / ".claude/skills", "new", "project")
        self.assertEqual(self.fill(), {**want, "project/new/SKILL.md": "project"})

    def test_a_project_skill_cannot_take_the_name_of_the_users(self):
        self.skill(self.user / ".claude/skills", "pm", "user")
        for top in (
            "name: pm",
            '"name": pm',
            "name : 'pm'",
            "name: pm # mine",
            "name: ship\nname: pm",
            "{name: pm}",
            "name: >\n  pm",
            'name: "\\x70m"',
            f"description: {'x' * 9000}\nname: pm",
        ):
            with self.subTest(top[:30]):
                path = self.folder / ".claude/skills/ship/SKILL.md"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"---\n{top}\n---\nx")
                self.assertEqual(self.fill(), {"personal/pm/SKILL.md": "user"})
        path.write_text('---\ndescription: "a name: b"\nname: "ship"  # ours\n---\nx')
        self.assertIn("project/ship/SKILL.md", self.fill())

    def test_the_projects_commands_come_as_skills(self):
        folder = self.folder / ".claude/commands"
        folder.mkdir(parents=True)
        (folder / "demo.md").write_text("---\ndescription: Make a demo: fast\n---\nOpen $ARGUMENTS\n")
        (folder / "web").mkdir()
        (folder / "web/seo.md").write_text("Check it\n")
        (folder / "ship.md").write_text("the command\n")
        (folder / "cut.md").write_text("---\ndisable-model-invocation: true\n---\nx")
        (self.user / "secret").write_text("KEY")
        (folder / "bad.md").symlink_to(self.user / "secret")
        self.skill(self.folder / ".claude/skills", "ship", "the skill")
        found = self.fill()
        self.assertEqual(
            sorted(found), ["commands/demo/SKILL.md", "commands/web:seo/SKILL.md", "project/ship/SKILL.md"]
        )
        self.assertTrue(
            found["commands/demo/SKILL.md"].startswith('---\nname: "demo"\ndescription: "Make a demo: fast"\n---\n')
        )
        self.assertTrue(found["commands/demo/SKILL.md"].endswith("\nOpen $ARGUMENTS\n"))

    def test_what_only_the_owner_starts_is_left_out(self):
        top = "---\nname: cut\ndisable-model-invocation: true\n---\nx"
        self.skill(self.folder / ".claude/skills", "cut", top)
        self.skill(self.folder / ".claude/skills", "talk", "x\ndisable-model-invocation: true\n")
        mine = self.skill(self.user / ".claude/skills", "commit", top.replace("cut", "commit"))
        self.skill(self.user / ".claude/skills", "pm")
        found = self.fill()
        self.assertIn("project/talk/SKILL.md", found)
        self.assertNotIn("project/cut/SKILL.md", found)
        said = " ".join(codex_skills.settings(self.folder, self.user))
        self.assertIn(f'{{path="{mine}",enabled=false}}', said)
        self.assertNotIn("/pm/", said)

    def test_a_link_gives_away_nothing_outside_the_folder(self):
        secret = self.user / "secret"
        secret.write_text("key")
        inside = self.skill(self.folder / "lab", "nhl", "inside")
        skills = self.folder / ".claude/skills"
        self.skill(skills, "ship")
        (skills / "nhl").symlink_to("../../lab/nhl")
        (skills / "bad").mkdir()
        (skills / "bad/SKILL.md").symlink_to(secret)
        (skills / "worse").symlink_to(self.user)
        self.assertEqual(self.fill(), {"project/ship/SKILL.md": "x", "project/nhl/SKILL.md": inside.read_text()})
        self.assertFalse(any(p.is_symlink() for p in (self.home / "skills").rglob("*")))

    def test_what_a_worker_left_in_its_home_is_not_followed(self):
        kept = self.skill(self.user, "mine")
        (self.home / "skills").symlink_to(self.user)
        self.assertEqual(self.fill(), {})
        self.assertTrue(kept.is_file())

    def test_too_much_is_refused(self):
        self.skill(self.folder / ".claude/skills", "ship")
        with unittest.mock.patch.object(codex_skills, "SIZE_MAX", 100), self.assertRaisesRegex(ValueError, "too large"):
            self.fill()

    def test_what_codex_finds_by_itself_is_off(self):
        paths = [self.skill(root / ".agents/skills", "pm") for root in (self.folder, self.user)]
        said = codex_skills.settings(self.folder, self.user)
        listed = ",".join(f'{{path="{path}",enabled=false}}' for path in sorted(map(str, paths)))
        self.assertIn(f"skills.config=[{listed}]", said)
        self.assertIn("skills.bundled.enabled=false", said)


if __name__ == "__main__":
    unittest.main()
