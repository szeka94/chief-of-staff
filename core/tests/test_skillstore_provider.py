"""Check skill selection, provenance and invalid role lists."""

from __future__ import annotations

import ast
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from skillstore.provider import Refused, Skill, skills_for
from specialists import store


class RoleSkillsTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        self.root = Path(folder.name) / "root"
        self.sets = self.root / "core" / "skill-sets.toml"
        self.sets.parent.mkdir(parents=True)
        shutil.copyfile(CORE / "skill-sets.toml", self.sets)
        self.config = store.store_skills_config(self.home)
        self.config.parent.mkdir(parents=True)

    def skill(self, folder: Path, name: str) -> Path:
        path = folder / name
        path.mkdir(parents=True, exist_ok=True)
        (path / "SKILL.md").touch()
        return path

    def test_defaults_match_existing_core_skill_sets(self) -> None:
        tree = ast.parse((CORE / "bin" / "new-initiative-manager.py").read_text(encoding="utf-8"))
        legacy = next(
            ast.literal_eval(node.value)
            for node in tree.body
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SKILLS" for t in node.targets)
        )
        manager = skills_for("manager", self.home)
        self.assertEqual(
            manager, [Skill(p.parent.name, p.parent, "core") for p in sorted(store.core_skills().glob("*/SKILL.md"))]
        )
        self.assertEqual([s.name for s in skills_for("initiative-manager", self.home)], list(legacy))
        for role in ("agent", "ticket-agent"):
            self.assertEqual(skills_for(role, self.home), [])

    def test_store_names_are_opt_in_and_ordered_by_role(self) -> None:
        core = self.skill(store.core_skills(self.root), "record")
        (core.parent / "notes").mkdir()
        stamps = self.skill(store.store_skills(self.home), "stamp-document")
        cards = self.skill(store.store_skills(self.home), "write-card")
        self.assertEqual(skills_for("manager", self.home, root=self.root), [Skill("record", core, "core")])
        self.config.write_text(
            'manager = ["write-card", "stamp-document"]\nagent = ["stamp-document"]', encoding="utf-8"
        )
        self.assertEqual(
            skills_for("manager", self.home, root=self.root),
            [
                Skill("record", core, "core"),
                Skill("write-card", cards, "store"),
                Skill("stamp-document", stamps, "store"),
            ],
        )
        self.assertEqual(skills_for("agent", self.home, root=self.root), [Skill("stamp-document", stamps, "store")])
        self.assertEqual(skills_for("ticket-agent", self.home, root=self.root), [])

    def test_invalid_roles_and_lists_are_refused(self) -> None:
        for role, name, problem in (
            ("other", "", "unknown skill role"),
            ("agent", "card", "do not take one"),
            ("specialist", "", "requires a class name"),
        ):
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, problem):
                skills_for(role, self.home, name, root=self.root)
        for config, problem in (
            ("agent = [", "line 1"),
            ("other = []", "unknown role"),
            ('agent = "card"', "list of skill names"),
            ('agent = ["*"]', "list of skill names"),
            ('agent = ["../card"]', "list of skill names"),
            ('agent = ["card"]', "no SKILL.md"),
        ):
            self.config.write_text(config, encoding="utf-8")
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, problem):
                skills_for("agent", self.home, root=self.root)
        self.sets.unlink()
        with self.assertRaises(FileNotFoundError):
            skills_for("agent", self.home, root=self.root)

    def test_collision_is_not_resolved_by_precedence(self) -> None:
        self.skill(store.core_skills(self.root), "stamp-document")
        self.skill(store.store_skills(self.home), "stamp-document")
        self.config.write_text('manager = ["stamp-document"]', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "collision.*stamp-document.*core and store"):
            skills_for("manager", self.home, root=self.root)

    def test_store_skill_cannot_alias_an_unavailable_specialist_skill(self) -> None:
        target = self.skill(store.class_skills(self.home, "card"), "write-card")
        alias = store.store_skill(self.home, "write-card")
        alias.parent.mkdir(parents=True)
        alias.symlink_to(target, target_is_directory=True)
        self.config.write_text('agent = ["write-card"]', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "must not link"):
            skills_for("agent", self.home, root=self.root)

    def test_no_specialist_is_available_without_a_class(self) -> None:
        self.assertEqual(skills_for("agent", self.home, initiative="shop", root=self.root), [])
        with self.assertRaisesRegex(Refused, "specialist.toml|No such file") as refused:
            skills_for("specialist", self.home, "card", initiative="shop", root=self.root)
        self.assertEqual(refused.exception.task, "")
        self.assertFalse(store.classes_dir(self.home).exists())
