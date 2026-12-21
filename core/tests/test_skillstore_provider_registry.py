"""Exercise the provider with the real manifest, interface and registry readers."""

from __future__ import annotations

import ast
import json
import re
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from skillstore.provider import Refused, Skill, skills_for
from specialists import interface, manifest, registry, store

_AT = "2030-03-11T09:15:00"
_APPROVED = {"by": "owner", "at": _AT, "attention": "manager.shop"}
_TASK = "briefs/shop-interface.md"


def _record(path: Path, **data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, **data}), encoding="utf-8")


class SpecialistSkillsTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        self.shop = store.HomeRef.for_initiative("shop")
        self.owner = store.HomeRef.owner()
        self.runner = Mock(return_value=interface.CheckResult(True, "sample passed"))
        self.run_check = registry.Run(self.runner, _AT)
        for name in ("stamp", "card"):
            class_dir = store.class_dir(self.home, name)
            shutil.copytree(CORE / "examples" / "specialists" / name, class_dir)
            item = manifest.load(class_dir).specialist
            self.assertIsNotNone(item)
            _record(
                store.class_onboarding(self.home, name),
                **{"class": name, "state": "onboarded", "class_sha": item.class_sha, "approved": _APPROVED},
            )

    def prepare(self, name: str, ref: store.HomeRef, skill: str) -> Path:
        folder = store.interface_dir(self.home, ref, name)
        shutil.copytree(store.class_interface_sample(self.home, name), folder)
        path = store.interface_skills(self.home, ref, name) / skill
        path.mkdir(parents=True)
        (path / "SKILL.md").touch()
        _record(
            store.instance_onboarding(self.home, ref, name),
            **{"class": name, "home": ref.label, "state": "suspended", "approved": _APPROVED, "task": _TASK},
        )
        return path

    def check(self, name: str, ref: store.HomeRef) -> bool:
        return registry.execute(self.home, registry.Command("check", name, ref), self.run_check)[0]

    def test_skills_mode_requires_a_passing_check_for_this_initiative(self) -> None:
        custom = self.prepare("stamp", self.shop, "shop-stamp")
        self.assertEqual(skills_for("agent", self.home, initiative="shop"), [])
        self.assertTrue(self.check("stamp", self.shop))
        for role in ("manager", "initiative-manager", "agent", "ticket-agent"):
            with self.subTest(role=role):
                self.assertEqual(skills_for(role, self.home, initiative="blog"), skills_for(role, self.home))
                self.assertEqual(
                    skills_for(role, self.home, initiative="shop"),
                    [
                        *skills_for(role, self.home),
                        Skill("stamp-document", store.class_skill(self.home, "stamp", "stamp-document"), "class:stamp"),
                        Skill("shop-stamp", custom, "interface:stamp"),
                    ],
                )
        with self.assertRaisesRegex(Refused, "brand/brand.toml missing"):
            skills_for("specialist", self.home, "card", initiative="blog")
        with self.assertRaisesRegex(Refused, "not a session-mode class"):
            skills_for("specialist", self.home, "stamp", initiative="shop")
        self.runner.assert_called_once()

    def test_deleting_a_required_part_removes_skills_without_writing(self) -> None:
        self.prepare("stamp", self.shop, "shop-stamp")
        self.assertTrue(self.check("stamp", self.shop))
        record = store.instance_onboarding(self.home, self.shop, "stamp")
        original = record.read_bytes()
        (store.interface_dir(self.home, self.shop, "stamp") / "docs" / "stamp.txt").unlink()
        with patch.object(interface, "run_process", side_effect=AssertionError("selection must not run a check")):
            self.assertEqual(skills_for("agent", self.home, initiative="shop"), [])
        self.assertEqual(record.read_bytes(), original)
        self.assertFalse(self.check("stamp", self.shop))
        self.assertEqual(json.loads(record.read_bytes())["state"], "suspended")

    def test_session_mode_is_explicit_and_reports_the_onboarding_task(self) -> None:
        custom = self.prepare("card", self.owner, "ann-card")
        with self.assertRaises(Refused) as ctx:
            skills_for("specialist", self.home, "card")
        self.assertEqual(ctx.exception.task, _TASK)
        self.assertIn("needs a check", ctx.exception.reason)
        self.assertTrue(self.check("card", self.owner))
        self.assertEqual(
            skills_for("specialist", self.home, "card"),
            [
                Skill("write-card", store.class_skill(self.home, "card", "write-card"), "class:card"),
                Skill("ann-card", custom, "interface:card"),
            ],
        )
        self.prepare("card", self.shop, "shop-card")
        self.assertTrue(self.check("card", self.shop))
        self.assertEqual(skills_for("agent", self.home, initiative="shop"), [])
        (store.class_dir(self.home, "card") / "mission.md").write_text("Make a card for Ann.", encoding="utf-8")
        with self.assertRaisesRegex(Refused, "class changed"):
            skills_for("specialist", self.home, "card")

    def test_interface_cannot_replace_a_class_skill(self) -> None:
        self.prepare("card", self.shop, "write-card")
        self.assertTrue(self.check("card", self.shop))
        with self.assertRaisesRegex(ValueError, "collision.*write-card.*class:card and interface:card"):
            skills_for("specialist", self.home, "card", initiative="shop")


class SpecialistSkillBoundaryTest(unittest.TestCase):
    def test_skill_folder_resolution_is_reserved_for_the_provider(self) -> None:
        resolvers = {"class_skill", "class_skills", "interface_skills"}
        allowed = {Path("lib/specialists/store.py"), Path("lib/skillstore/provider.py")}
        users = set()
        for area in ("lib", "bin"):
            for path in (CORE / area).rglob("*.py"):
                tree = ast.parse(path.read_bytes())
                names = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
                names.update(node.name for node in ast.walk(tree) if isinstance(node, ast.alias))
                names.update(node.id for node in ast.walk(tree) if isinstance(node, ast.Name))
                if names & resolvers:
                    users.add(path.relative_to(CORE))
        self.assertEqual(users, allowed)

    def test_specialist_skill_paths_are_not_rebuilt_by_callers(self) -> None:
        bypasses = []
        for area in ("lib", "bin"):
            for path in (CORE / area).rglob("*.py"):
                if path == CORE / "lib" / "specialists" / "store.py":
                    continue
                tree = ast.parse(path.read_bytes())
                bypasses.extend((path.relative_to(CORE), line) for line in _specialist_paths(tree))
        self.assertEqual(bypasses, [])


def _specialist_paths(tree: ast.Module) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.BinOp, ast.Call, ast.JoinedStr)):
            continue
        text = ast.unparse(node)
        specialist_root = re.search(r"\b(specialists|class_dir|interface_dir|instance_dir)\b", text)
        if specialist_root and re.search(r"(?:['\"]|/)skills(?:['\"]|/)", text):
            lines.append(node.lineno)
    return lines
