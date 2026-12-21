"""Exercise both onboarding records and the single availability answer."""

from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import attention
from specialists import interface, registry, store

TASK = "briefs/card-interface.md"
AT = "2030-03-11T09:15:00"


class RegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.ref = store.HomeRef.parse("shop")
        self.class_folder = store.class_dir(self.home, "card")
        shutil.copytree(CORE / "examples" / "specialists" / "card", self.class_folder)
        self.class_path = store.class_onboarding(self.home, "card")
        self.home_path = store.instance_onboarding(self.home, self.ref, "card")
        self.folder = store.interface_dir(self.home, self.ref, "card")
        self.brand = self.folder / "brand" / "brand.toml"
        self.runner = Mock(return_value=interface.CheckResult(True, "card made"))
        self.run_check = registry.Run(self.runner, AT)
        shop = self.home / "initiatives" / "shop"
        shop.mkdir(parents=True)
        (shop / "initiative.toml").touch()

    def command(self, action, ref=None, **options):
        return registry.execute(self.home, registry.Command(action, "card", ref, **options), self.run_check)

    def available(self, ref=None, *, refresh=False):
        return registry.availability(self.home, ref or self.ref, "card", run_check=self.run_check if refresh else None)

    def item(self, prompt, *, key="card", choice="Approve", by="owner", status="answered"):
        queue = attention.queue_dir(self.home)
        item_id = f"manager.{key}"
        path = queue / "closed" / f"{item_id}-20300311-091500.md" if status != "open" else queue / f"{item_id}.md"
        fields = {
            "key": key,
            "title": "Onboard card",
            "kind": "approve",
            "status": status,
            "decide": prompt,
            "decided_by": by,
            "answered": AT,
            "answered_via": "panel",
            "answer": {"choice": choice},
        }
        attention.write(path, fields, "Review the card class.")
        return item_id

    def approve_class(self):
        ok, message = self.command("dry-run")
        self.assertTrue(ok)
        self.assertEqual(
            self.command("approve", attention_id=self.item(message.splitlines()[-1])), (True, "onboarded into cos")
        )

    def prep_home(self):
        self.assertTrue(self.command("onboard", self.ref, task=TASK)[0])
        shutil.copytree(store.class_interface_sample(self.home, "card"), self.folder)

    def enable_home(self):
        self.prep_home()
        self.assertEqual(self.command("check", self.ref), (True, "card made"))

    def bind_notes(self, server="notes"):
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            '[mcp.notes]\ncommand = "notes"\n\n[mcp.wiki]\ncommand = "wiki"\n', encoding="utf-8"
        )
        (self.folder / "interface.toml").write_text(f'[mcp]\nnotes = "{server}"\n', encoding="utf-8")

    def test_the_class_approval_covers_every_home_that_has_what_it_needs(self) -> None:
        self.assertEqual(self.command("list"), (True, "card"))
        self.assertEqual(self.available().state, registry.CLASS)
        self.assertIn("not onboarded into cos", self.available().reason)
        self.assertFalse(self.command("status")[0])
        self.approve_class()
        self.assertTrue(self.command("status")[0])
        self.assertEqual(json.loads(self.class_path.read_text())["approved"]["covers"], ["policy", "mcp", "secrets"])
        blog = store.HomeRef.parse("blog")
        self.assertEqual(self.available(blog, refresh=True), (False, "brand/brand.toml missing", "", registry.SETUP))
        self.assertFalse(store.instance_onboarding(self.home, blog, "card").exists())
        self.command("onboard", self.ref, task=TASK)
        self.assertEqual(json.loads(self.home_path.read_text())["state"], "pending")
        self.assertEqual(self.available(refresh=True), (False, "brand/brand.toml missing", TASK, registry.SETUP))
        self.assertEqual(self.runner.call_count, 1)
        self.assertEqual(self.command("check", self.ref), (False, "brand/brand.toml missing"))
        shutil.copytree(store.class_interface_sample(self.home, "card"), self.folder)
        self.assertEqual(self.available().state, registry.CHECK)
        self.assertEqual(self.available(refresh=True), (True, "", TASK, registry.READY))
        self.assertEqual(json.loads(self.home_path.read_text())["state"], "onboarded")
        self.assertNotIn("approved", json.loads(self.home_path.read_text()))
        self.assertTrue(self.command("status", self.ref)[0])
        self.assertEqual(registry.enabled_instances(self.home), ((self.ref, "card"),))
        self.assertFalse(self.available(store.HomeRef.owner()).ok)
        with self.assertRaisesRegex(ValueError, "nothing to approve"):
            self.command("approve", self.ref, attention_id="manager.card-shop")

    def test_a_class_that_needs_nothing_is_ready_in_any_home_after_its_check(self) -> None:
        shutil.rmtree(self.class_folder / "interface")
        manifest = self.class_folder / "specialist.toml"
        manifest.write_text(
            manifest.read_text().replace('required = ["brand/brand.toml"]', "required = []"), encoding="utf-8"
        )
        self.approve_class()
        self.assertEqual(self.available().state, registry.CHECK)
        self.assertTrue(self.available(refresh=True).ok)
        self.assertEqual(json.loads(self.home_path.read_text())["state"], "onboarded")

    def test_an_mcp_binding_needs_the_owners_click_for_that_home(self) -> None:
        self.approve_class()
        self.enable_home()
        self.bind_notes()
        ok, message = self.command("check", self.ref)
        self.assertTrue(ok)
        prompt = message.splitlines()[-1]
        self.assertTrue(prompt.startswith("Connect card to initiative shop's MCP servers (notes -> notes)"), prompt)
        self.assertEqual(self.available().state, registry.APPROVAL)
        self.assertIn("notes -> notes", self.available().reason)
        self.assertEqual(
            self.command("approve", self.ref, attention_id=self.item(prompt, key="card-shop")),
            (True, "MCP bindings approved for shop"),
        )
        self.assertEqual(json.loads(self.home_path.read_text())["approved"]["bindings"], {"notes": "notes"})
        self.assertTrue(self.available().ok)
        with self.assertRaisesRegex(ValueError, "already approved these MCP bindings"):
            self.command("approve", self.ref, attention_id="manager.card-shop")
        self.bind_notes("wiki")
        self.assertEqual(self.available(refresh=True).state, registry.APPROVAL)
        record = json.loads(self.home_path.read_text())
        del record["approved"]["bindings"]
        self.home_path.write_text(json.dumps(record), encoding="utf-8")
        self.assertTrue(self.available().ok, "an approval from before bindings were tracked covers the interface")

    def test_approval_needs_a_matching_affirmative_owner_answer(self) -> None:
        with self.assertRaisesRegex(ValueError, "passing dry-run"):
            self.command("approve", attention_id="manager.card")
        _, text = self.command("dry-run")
        prompt = text.splitlines()[-1]
        with self.assertRaisesRegex(ValueError, "no item"):
            self.command("approve", attention_id="manager.missing")
        for key, status, by in (
            ("open", "open", "owner"),
            ("drop", "dropped", "owner"),
            ("shell", "answered", "shell"),
        ):
            item = self.item(prompt, key=key, status=status, by=by)
            with self.assertRaisesRegex(ValueError, "owner's answer"):
                self.command("approve", attention_id=item)
        for key, decide, choice in (("unrelated", "Onboard stamp?", "Approve"), ("no", prompt, "Not yet")):
            item = self.item(decide, key=key, choice=choice)
            with self.assertRaisesRegex(ValueError, "must say Approve"):
                self.command("approve", attention_id=item)
        self.assertEqual(json.loads(self.class_path.read_text())["state"], "pending")
        item = self.item(prompt)
        self.command("approve", attention_id=item)
        self.prep_home()
        self.bind_notes()
        with self.assertRaisesRegex(ValueError, "passing check"):
            self.command("approve", self.ref, attention_id=item)
        _, message = self.command("check", self.ref)
        with self.assertRaisesRegex(ValueError, "must say Approve"):
            self.command("approve", self.ref, attention_id=item)
        home_item = self.item(message.splitlines()[-1], key="shop")
        self.brand.write_text("new brand", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "passing check"):
            self.command("approve", self.ref, attention_id=home_item)

    def test_recheck_on_change_and_recover_without_another_approval(self) -> None:
        self.approve_class()
        self.enable_home()
        self.assertTrue(self.available(refresh=True).ok)
        self.assertEqual(self.runner.call_count, 2)
        brand = self.brand.read_text()
        self.brand.unlink()
        self.assertIn("brand/brand.toml missing", self.available().reason)
        self.assertEqual(json.loads(self.home_path.read_text())["state"], "onboarded")
        self.assertFalse(self.available(refresh=True).ok)
        self.assertEqual(self.runner.call_count, 2)
        self.assertEqual(json.loads(self.home_path.read_text())["state"], "suspended")
        self.brand.write_text(brand, encoding="utf-8")
        self.assertTrue(self.available(refresh=True).ok)
        self.brand.write_text("new brand", encoding="utf-8")
        self.assertIn("needs a check", self.available().reason)
        self.runner.return_value = interface.CheckResult(False, "can't make a card")
        self.assertEqual(self.available(refresh=True).reason, "can't make a card")
        self.assertEqual(json.loads(self.home_path.read_text())["state"], "suspended")
        self.runner.return_value = interface.CheckResult(True, "card made")
        self.assertFalse(self.available(refresh=True).ok)
        self.assertTrue(self.command("check", self.ref)[0])
        self.assertEqual(self.available(), (True, "", TASK, registry.READY))

    def test_class_change_requires_a_new_dry_run_and_owner_approval(self) -> None:
        self.approve_class()
        self.enable_home()
        (self.class_folder / "mission.md").write_text("Make a card for Ann.", encoding="utf-8")
        self.assertIn("class changed", self.available(refresh=True).reason)
        self.assertEqual(self.runner.call_count, 2)
        with self.assertRaisesRegex(ValueError, "passing dry-run"):
            self.command("approve", attention_id="manager.card")
        _, message = self.command("dry-run")
        with self.assertRaisesRegex(ValueError, "must say Approve"):
            self.command("approve", attention_id="manager.card")
        self.command("approve", attention_id=self.item(message.splitlines()[-1], key="changed"))
        self.assertIn("needs a check", self.available().reason)
        self.assertTrue(self.available(refresh=True).ok)

    def test_suspend_and_conflicting_or_invalid_records(self) -> None:
        self.approve_class()
        with self.assertRaisesRegex(ValueError, "no initiative"):
            self.command("onboard", store.HomeRef.parse("blog"), task=TASK)
        with self.assertRaisesRegex(ValueError, "relative"):
            self.command("onboard", self.ref, task="../briefs/card.md")
        with self.assertRaisesRegex(ValueError, "no initiative"):
            self.command("check", store.HomeRef.parse("blog"))
        with self.assertRaisesRegex(ValueError, "run check"):
            self.command("suspend", self.ref)
        self.enable_home()
        self.assertEqual(self.command("onboard", self.ref, task="briefs/again.md"), (True, "task: briefs/again.md"))
        self.assertEqual(self.command("suspend", self.ref), (True, "suspended for shop"))
        self.assertEqual(self.available(refresh=True).state, registry.SUSPENDED)
        self.assertTrue(self.command("check", self.ref)[0])
        self.assertTrue(self.available().ok)
        self.home_path.write_text('{"class": "stamp", "home": "shop", "version": 1}', encoding="utf-8")
        self.assertIn("not an onboarding record", self.available().reason)

    def test_check_that_changes_inputs_does_not_pass(self) -> None:
        self.approve_class()
        self.prep_home()

        def changes_interface(_invocation):
            self.brand.write_text("new brand", encoding="utf-8")
            return interface.CheckResult(True, "card made")

        self.runner.side_effect = changes_interface
        self.assertEqual(
            self.command("check", self.ref), (False, "Class or interface changed during the check; check again.")
        )
