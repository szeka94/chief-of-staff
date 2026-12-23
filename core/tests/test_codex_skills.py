"""A Codex worker gets the skills Claude Code has in the same folder."""

from __future__ import annotations

import os
import re
import shutil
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
        walk = os.walk(self.home / "skills", followlinks=True)
        files = [Path(folder) / "SKILL.md" for folder, _, names in walk if "SKILL.md" in names]
        return {str(p.relative_to(self.home / "skills")): p.read_text() for p in files}

    def links(self) -> list[Path]:
        return [path for path in (self.home / "skills").rglob("*") if path.is_symlink()]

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
            f"name: x{' ' * 60000}!",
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
        synced = self.skill(self.user / ".claude/skills/synced/team", "ask")
        found = self.fill()
        self.assertEqual(
            set(found), {"project/talk/SKILL.md", "personal/pm/SKILL.md", "personal/synced/team/ask/SKILL.md"}
        )
        links = {str(p.relative_to(self.home / "skills/personal")): p.resolve() for p in self.links()}
        pm = self.user / ".claude/skills/pm"
        self.assertEqual(links, {"pm": pm, "synced/team/ask": synced.parent})
        self.assertEqual(codex_skills.readable(self.user), {pm, synced.parent})
        said = " ".join(codex_skills.settings(self.home, self.folder, self.user))
        self.assertNotIn(str(mine), said)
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

    def off(self) -> list[str]:
        self.fill()
        said = next(
            a for a in codex_skills.settings(self.home, self.folder, self.user) if a.startswith("skills.config")
        )
        return re.findall(r'path="([^"]*)"', said)

    def test_what_codex_finds_by_itself_is_off(self):
        elsewhere = self.skill(self.user / "lab", "far")
        paths = [self.skill(self.folder / ".codex/skills", "own"), elsewhere]
        paths += [self.skill(root / ".agents/skills", "pm") for root in (self.folder, self.user)]
        (self.folder / ".agents/skills/far").symlink_to(elsewhere.parent)
        (self.folder / ".agents/skills/loop").symlink_to(self.folder / ".agents")
        self.assertEqual(self.off(), sorted(map(str, paths)))
        self.assertIn("skills.bundled.enabled=false", codex_skills.settings(self.home, self.folder, self.user))

    def test_a_skill_inside_a_skill_is_off(self):
        self.skill(self.folder / ".claude/skills", "ok")
        mine = self.skill(self.user / ".claude/skills", "pm")
        nested = [self.skill(mine.parent / "a/b/c", "cut")]
        self.skill(self.folder / ".claude/skills/ok", "sub", "---\nname: pm\n---\nx")
        nested.append(self.home / "skills/project/ok/sub/SKILL.md")
        self.assertEqual(self.off(), sorted(map(str, nested)))

    def test_a_folder_called_like_a_skill_file_is_gone_into(self):
        path = self.skill(self.folder / ".agents/skills/x/SKILL.md", "y", "---\nname: pm\n---\nx")
        self.assertEqual(self.off(), [str(path)])

    def test_what_stops_a_start_is_named(self):
        skills = self.folder / ".agents/skills"
        self.assertEqual(self.off(), [])
        self.skill(skills, "a\x7fb")
        self.assertIn("a\\u007fb", self.off()[0])
        odd = self.skill(skills, os.fsdecode(b"bad\xff"))
        with self.assertRaisesRegex(ValueError, r"bad\\udcff.*isn't UTF-8"):
            self.off()
        shutil.rmtree(odd.parent)
        with (
            unittest.mock.patch.object(codex_skills, "SETTING_MAX", 10),
            self.assertRaisesRegex(ValueError, "1 are in"),
        ):
            self.off()
        for number in range(4):
            (self.user / f"big/{number}").mkdir(parents=True)
        (skills / "link").symlink_to(self.user / "big")
        with (
            unittest.mock.patch.object(codex_skills, "FOLDERS_MAX", 5),
            self.assertRaisesRegex(ValueError, "skills/link' leads to too many"),
        ):
            self.off()

    def test_one_skill_in_two_places_stays_on(self):
        mine = self.skill(self.user / ".claude/skills", "pm")
        (self.user / ".agents/skills").mkdir(parents=True)
        (self.user / ".agents/skills/pm").symlink_to(mine.parent)
        self.assertEqual(self.off(), [])

    def test_a_command_keeps_every_line(self):
        folder = self.folder / ".claude/commands"
        folder.mkdir(parents=True)
        texts = {
            "plain": "Ship it.\n---\nNEVER push to main\n---\nThen stop.\n",
            "top": "---\nNEVER push to main\n---\nShip it.\n",
            "windows": "---\r\ndescription: d\r\n---\r\nNEVER push to main\r\n",
        }
        for name, text in texts.items():
            (folder / f"{name}.md").write_bytes(text.encode())
        found = self.fill()
        for name, text in texts.items():
            with self.subTest(name):
                self.assertTrue(found[f"commands/{name}/SKILL.md"].endswith("\n\n" + text.replace("\r\n", "\n")))

    def test_a_command_that_cannot_be_a_skill_is_named_and_the_rest_stay(self):
        folder = self.folder / ".claude/commands"
        (folder / "a").mkdir(parents=True)
        (folder / "x.md").mkdir()
        odd = ["..md", ".md", f"{'n' * 220}.md", "\u00e9.md", "q'.md", 'a"b.md']
        for name in ("a/b.md", "a:b.md", *odd, "ok.md"):
            (folder / name).write_text(name)
        left_out = codex_skills.fill(self.home, self.folder, self.user)
        self.assertEqual(sorted(left_out), sorted(["a:b.md", *odd]))
        self.assertEqual(sorted(p.name for p in (self.home / "skills/commands").iterdir()), ["a:b", "ok"])

    def test_a_command_whose_name_is_no_text_is_named(self):
        folder = self.folder / ".claude/commands"
        folder.mkdir(parents=True)
        (folder / "ok.md").write_text("a")
        with open(os.fsencode(folder) + b"/caf\xe9.md", "wb") as out:
            out.write(b"a")
        self.assertEqual(codex_skills.fill(self.home, self.folder, self.user), ["caf\ufffd.md"])
        self.assertTrue((self.home / "skills/commands/ok/SKILL.md").is_file())

    def test_a_skill_kept_elsewhere_can_be_read_and_nothing_around_it(self):
        own = self.user / ".claude/skills"
        self.skill(self.user / "notes/skills", "pdf")
        self.skill(own, "near")
        (own / "pdf").symlink_to(self.user / "notes/skills/pdf")
        self.assertEqual(codex_skills.readable(self.user), {own / "near", self.user / "notes/skills/pdf"})
        settings = self.user / "dotfiles/.config"
        settings.mkdir(parents=True)
        (self.user / ".config").symlink_to(settings)
        # A link to a folder with everything in it opens none of it.
        for top in (self.user, self.user.parent, own, own.parent, settings.parent):
            (top / "SKILL.md").write_text("x")
            (own / "all").unlink(missing_ok=True)
            (own / "all").symlink_to(top)
            with self.subTest(str(top)):
                self.assertNotIn(top, codex_skills.readable(self.user))

    def test_a_skill_with_one_inside_that_only_the_owner_starts_is_left_out(self):
        own = self.user / ".claude/skills"
        self.skill(own, "plain")
        self.skill(own, "outer")
        self.skill(own / "outer/more", "cut", "---\ndisable-model-invocation: true\n---\nx")
        self.assertEqual(list(self.fill()), ["personal/plain/SKILL.md"])
        self.assertEqual([skill.name for skill in codex_skills.mixed(self.user)], ["outer"])
        self.assertEqual(codex_skills.readable(self.user), {own / "plain"})

    def test_a_skill_with_one_inside_that_cannot_be_read_is_left_out(self):
        own = self.user / ".claude/skills"
        for name in ("plain", "gone", "loop", "folder", "shut", "top"):
            self.skill(own, name)
        for name, to in (("gone", "nowhere"), ("loop", "SKILL.md")):
            (own / name / "in").mkdir()
            (own / name / "in/SKILL.md").symlink_to(to)
        (own / "folder/in/SKILL.md").mkdir(parents=True)
        for path in (self.skill(own / "shut", "in"), own / "top/SKILL.md"):
            path.chmod(0)
        self.skill(own, "dark").parent.chmod(0)  # not seen as a skill at all
        self.addCleanup((own / "dark").chmod, 0o700)
        self.assertEqual(list(self.fill()), ["personal/plain/SKILL.md"])
        left_out = [skill.name for skill in codex_skills.mixed(self.user)]
        self.assertEqual(left_out, ["folder", "gone", "loop", "shut", "top"])
        codex_skills.settings(self.home, self.folder, self.user)

    def test_a_skill_whose_folder_codex_takes_for_a_pattern_is_left_out(self):
        own = self.user / ".claude/skills"
        for name in ("plain", "a[b]", "a*", "a?"):
            self.skill(own, name)
        self.skill(self.user / "notes [old]", "far")
        (own / "far").symlink_to(self.user / "notes [old]/far")
        self.assertEqual(list(self.fill()), ["personal/plain/SKILL.md"])
        self.assertEqual([skill.name for skill in codex_skills.mixed(self.user)], ["a*", "a?", "a[b]", "far"])
        self.assertEqual(codex_skills.readable(self.user), {own / "plain"})

    def test_keys_in_a_skill_stay_closed(self):
        skill = self.skill(self.user / ".claude/skills", "pdf").parent
        (skill / "sub/.ssh").mkdir(parents=True)
        names = (".env", ".env.local", ".envrc", "secrets.json", "sub/a.pem.old", "sub/shop.env")
        names = (*names, "sub/ID_RSA", "sub/a.pem", ".npmrc", "sub/.ssh/config")
        for name in (*names, "keys.md", "env.py", "sub/key", ".env.example"):
            (skill / name).touch()
        (skill / "b.key").symlink_to("a")
        want = {skill / name for name in names[:-1]} | {skill / "sub/.ssh"}
        self.assertEqual(codex_skills.secrets(skill), want)

    def test_a_link_to_itself_leads_nowhere(self):
        for place in (self.folder / ".agents/skills", self.folder / ".claude/skills", self.user / ".claude/skills"):
            place.parent.mkdir(parents=True, exist_ok=True)
            place.symlink_to(place)
        inside = self.folder / ".codex/skills/again"
        inside.parent.mkdir(parents=True)
        inside.symlink_to(inside)
        self.assertEqual(self.fill(), {})
        self.assertIn("skills.config=[]", codex_skills.settings(self.home, self.folder, self.user))


if __name__ == "__main__":
    unittest.main()
