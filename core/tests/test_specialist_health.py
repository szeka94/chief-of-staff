"""Run the bundled health source and watchdog in temporary homes."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import watch
from herdr import HerdrError, Snapshot
from specialists import interface, registry, store
from test_specialists_standing import NAME, REF, ROOT, Base, configure

SOURCES = ROOT / "core" / "sources"


class SpecialistHealthTest(Base):
    def setUp(self):
        super().setUp()
        self.write('[parts]\nblog = "printf blog"\n')
        self.memory = {}
        self.addCleanup(patch.stopall)
        patch.dict("os.environ", {"HOME": str(self.home)}, clear=True).start()

    def sources(self, home, *overrides):
        return {s.name: s for s in watch.load_sources(SOURCES, *overrides, home=home)}

    def test_bundled_registration_is_opt_in_and_scoped(self):
        self.assertNotIn("specialist_health", self.sources(self.home))
        shop = self.home / "initiatives" / "shop"
        configure(self.home, state="pending")
        self.assertNotIn("specialist_health", self.sources(self.home))
        path = store.instance_onboarding(self.home, REF, NAME)
        record = json.loads(path.read_text())
        record["state"] = "suspended"
        path.write_text(json.dumps(record))
        self.manager_toml()
        self.assertIn("specialist_health", self.sources(shop))
        self.write('[parts]\nshop = "printf shop"\n', name="blog")
        blog = shop.parent / "blog"
        (blog / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "blog"\nparent = "{self.home}"\n'
        )
        self.assertNotIn("specialist_health", self.sources(blog))
        local = blog / "sources"
        local.mkdir()
        (local / "specialist_health.py").write_text(
            "from watch import Source\nclass Local(Source):\n    def poll(self, memory):\n        return []\n"
        )
        self.assertEqual(type(self.sources(blog, local)["specialist_health"]).__name__, "Local")
        (local / "specialist_health.py").unlink()
        (local / "specialist_health.py").symlink_to(SOURCES / "specialist_health.py")
        self.assertIn("specialist_health", self.sources(blog, local))
        (blog / "manager.toml").write_text('[instance]\nkind = "shop"\n')
        self.assertNotIn("specialist_health", self.sources(blog))

    def test_changes_run_approved_check_and_report_once(self):
        brand = configure(self.home)
        original = brand.read_bytes()
        self.manager_toml()
        src = self.sources(self.home / "initiatives" / "shop")["specialist_health"]
        self.assertEqual(src.poll(self.memory), [])
        brand.unlink()
        src.dry_run = True
        [signal] = src.poll({})
        self.assertEqual(signal.kind, "specialist_suspended")
        path = store.instance_onboarding(self.home, REF, NAME)
        self.assertEqual(json.loads(path.read_text())["state"], "onboarded")
        src.dry_run = False
        [signal] = src.poll(self.memory)
        self.assertEqual((signal.kind, signal.tag, signal.level), ("specialist_suspended", "shop", watch.IMPORTANT))
        self.assertIn("brand/brand.toml", signal.text)
        self.assertIn("briefs/card.md", signal.action)
        self.assertEqual(json.loads(path.read_text())["state"], "suspended")
        self.assertEqual(src.poll(self.memory), [])
        brand.write_bytes(original)
        with patch.object(interface, "run_process", return_value=interface.CheckResult(True, "ok")) as runner:
            [signal] = src.poll(self.memory)
            self.assertEqual((signal.kind, signal.level), ("specialist_back", watch.INFO))
            runner.assert_called_once()
        self.assertEqual(src.poll(self.memory), [])
        path.unlink()
        self.assertEqual(src.poll(self.memory), [])
        self.assertEqual(self.memory, {})

    def test_bus_branch_validator_is_read_only_and_rejects_invalid_targets(self):
        brand = configure(self.home)
        addr = "specialist.shop.card"
        self.assertEqual(registry.listeners(self.home), (addr,))
        self.assertIsNone(registry.validate_listener(self.home, addr, "shop"))
        for target, branch in [(addr, "blog"), (addr, ""), ("specialist:shop/card", "shop")]:
            self.assertIn("only allowed", registry.validate_listener(self.home, target, branch))
        brand.unlink()
        self.assertIn("not an available", registry.validate_listener(self.home, addr, "shop"))
        path = store.instance_onboarding(self.home, REF, NAME)
        self.assertEqual(json.loads(path.read_text())["state"], "onboarded")
        path.write_text("not a record")
        self.assertEqual(registry.listeners(self.home), ())

    def test_on_demand_is_watched_but_never_a_listener_or_part(self):
        configure(self.home, standing_class=False, state="suspended")
        self.assertEqual(registry.listeners(self.home), ())
        self.assertEqual(list(self.cos.load("shop").parts), ["blog"])
        [signal] = self.sources(self.home)["specialist_health"].poll(self.memory)
        self.assertEqual(signal.kind, "specialist_suspended")

    def test_watchdog_distinguishes_a_crash_from_an_intentional_stop(self):
        configure(self.home)
        active = store.standing_record(self.home, REF, NAME)
        active.write_text(json.dumps({"terminal": "t1"}))
        src = self.sources(self.home)["initiative_watchdog"]
        globals_ = src.poll.__globals__
        with patch.dict(globals_, {"Herdr": lambda _: self.herdr}):
            with patch.object(self.herdr, "available", return_value=False):
                self.assertEqual(src.poll(self.memory), [])
            with patch.object(self.herdr, "snapshot", side_effect=HerdrError("not ready")):
                self.assertEqual(src.poll(self.memory), [])
            [signal] = src.poll(self.memory)
            self.assertEqual((signal.kind, signal.tag), ("specialist_down", "shop"))
            self.assertEqual(src.poll(self.memory), [])
            live = Snapshot([], {"t2": {"agent": "claude-code"}})
            active.write_text(json.dumps({"terminal": "t2"}))
            with patch.object(self.herdr, "snapshot", return_value=live):
                [signal] = src.poll(self.memory)
                self.assertEqual(signal.kind, "specialist_up")
            active.unlink()
            self.assertEqual(src.poll(self.memory), [])
            self.assertEqual(self.memory, {})
