"""Path resolution for skills, specialist classes, instances and home references."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import paths
from specialists import store


class HomeRefTest(unittest.TestCase):
    def test_owner_ref(self) -> None:
        ref = store.HomeRef.owner()
        self.assertTrue(ref.is_owner)
        self.assertEqual(ref.initiative, "")
        self.assertEqual(ref.label, "owner")
        self.assertEqual(store.HomeRef(), ref)
        self.assertEqual(store.HomeRef.parse("owner"), ref)

    def test_initiative_ref(self) -> None:
        ref = store.HomeRef.for_initiative("shop")
        self.assertFalse(ref.is_owner)
        self.assertEqual(ref.initiative, "shop")
        self.assertEqual(ref.label, "shop")
        self.assertEqual(store.HomeRef.parse("shop"), ref)

    def test_invalid_refs(self) -> None:
        with self.assertRaises(ValueError):
            store.HomeRef.for_initiative("")
        for bad in ("../shop", "a/b", "shop.1", ".hidden"):
            with self.assertRaises(ValueError):
                store.HomeRef(bad)
            with self.assertRaises(ValueError):
                store.HomeRef.parse(bad)


class StorePathsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path("/tmp/cos-root")
        self.home = Path("/tmp/cos-home")

    def test_skill_roots(self) -> None:
        self.assertEqual(store.core_skills(), paths.ROOT / ".claude" / "skills")
        self.assertEqual(store.core_skills(self.root), self.root / ".claude" / "skills")
        self.assertEqual(store.store_dir(self.home), self.home / "store")
        self.assertEqual(store.store_skills(self.home), self.home / "store" / "skills")
        self.assertEqual(store.store_skills_config(self.home), self.home / "store" / "skills.toml")
        self.assertEqual(store.store_skill(self.home, "make-card"), self.home / "store" / "skills" / "make-card")

    def test_class_paths(self) -> None:
        base = self.home / "store" / "specialists" / "card"
        self.assertEqual(store.classes_dir(self.home), self.home / "store" / "specialists")
        self.assertEqual(store.class_dir(self.home, "card"), base)
        self.assertEqual(store.class_manifest(self.home, "card"), base / "specialist.toml")
        self.assertEqual(store.class_mission(self.home, "card"), base / "mission.md")
        self.assertEqual(store.class_mission(self.home, "card", "custom.md"), base / "custom.md")
        self.assertEqual(store.class_policy(self.home, "card"), base / "policy.json")
        self.assertEqual(store.class_policy(self.home, "card", "rules.json"), base / "rules.json")
        self.assertEqual(store.class_skills(self.home, "card"), base / "skills")
        self.assertEqual(store.class_skill(self.home, "card", "write-card"), base / "skills" / "write-card")
        self.assertEqual(store.class_interface_readme(self.home, "card"), base / "interface" / "README.md")
        self.assertEqual(store.class_bin(self.home, "card"), base / "bin")
        self.assertEqual(store.class_onboarding(self.home, "card"), base / "onboarding.json")

    def test_class_check_paths(self) -> None:
        base = self.home / "store" / "specialists" / "card"
        self.assertEqual(store.class_check(self.home, "card"), base / "check.py")
        self.assertEqual(store.class_check(self.home, "card", "check"), base / "check")

    def test_class_interface_sample_path(self) -> None:
        base = self.home / "store" / "specialists" / "card"
        self.assertEqual(store.class_interface_sample(self.home, "card"), base / "interface" / "sample")

    def test_initiative_instance_paths(self) -> None:
        ref = store.HomeRef.for_initiative("shop")
        base = self.home / "initiatives" / "shop" / "specialists" / "card"
        self.assertEqual(store.home_specialists_dir(self.home, ref), self.home / "initiatives" / "shop" / "specialists")
        self.assertEqual(store.instance_dir(self.home, ref, "card"), base)
        self.assertEqual(store.instance_onboarding(self.home, ref, "card"), base / "onboarding.json")
        self.assertEqual(store.interface_dir(self.home, ref, "card"), base / "interface")
        self.assertEqual(store.interface_config(self.home, ref, "card"), base / "interface" / "interface.toml")
        self.assertEqual(store.interface_skills(self.home, ref, "card"), base / "interface" / "skills")
        self.assertEqual(store.interface_tools(self.home, ref, "card"), base / "interface" / "tools")
        self.assertEqual(store.interface_docs(self.home, ref, "card"), base / "interface" / "docs")
        self.assertEqual(store.memory_dir(self.home, ref, "card"), base / "memory")
        self.assertEqual(store.jobs_dir(self.home, ref, "card"), base / "jobs")
        job = base / "jobs" / "2030-03-12-greeting"
        self.assertEqual(store.job_dir(self.home, ref, "card", "2030-03-12-greeting"), job)
        self.assertEqual(store.job_brief(self.home, ref, "card", "2030-03-12-greeting"), job / "brief.md")
        self.assertEqual(store.job_inputs(self.home, ref, "card", "2030-03-12-greeting"), job / "inputs.toml")
        self.assertEqual(store.job_record(self.home, ref, "card", "2030-03-12-greeting"), job / "job.json")
        self.assertEqual(store.job_output(self.home, ref, "card", "2030-03-12-greeting"), job / "output.md")
        self.assertEqual(store.job_corrections(self.home, ref, "card", "2030-03-12-greeting"), job / "corrections.md")
        self.assertEqual(store.transcripts_dir(self.home, ref, "card"), base / "transcripts")
        self.assertEqual(
            store.job_transcripts(self.home, ref, "card", "2030-03-12-greeting"),
            base / "transcripts" / "2030-03-12-greeting",
        )

    def test_owner_instance_paths(self) -> None:
        ref = store.HomeRef.owner()
        base = self.home / "owner" / "specialists" / "card"
        self.assertEqual(store.home_specialists_dir(self.home, ref), self.home / "owner" / "specialists")
        self.assertEqual(store.instance_dir(self.home, ref, "card"), base)
        self.assertEqual(store.job_dir(self.home, ref, "card", "2030-03-12-card"), base / "jobs" / "2030-03-12-card")

    def test_rejects_bad_segment_names(self) -> None:
        ref = store.HomeRef.owner()
        for bad in ("", "..", "a/b", "card.toml"):
            with self.assertRaises(ValueError):
                store.store_skill(self.home, bad)
            with self.assertRaises(ValueError):
                store.class_dir(self.home, bad)
            with self.assertRaises(ValueError):
                store.instance_dir(self.home, ref, bad)
            with self.assertRaises(ValueError):
                store.job_dir(self.home, ref, "card", bad)
            with self.assertRaises(ValueError):
                store.job_transcripts(self.home, ref, "card", bad)
