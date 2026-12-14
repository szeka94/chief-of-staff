"""Exercise standing parts through cos and the checked launch assembly in-process."""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from specialists import interface, manifest, registry, standing, store
from test_cos import ROOT, Base, cos

REF = store.HomeRef.for_initiative("shop")
NAME = "card"
AT = datetime(2030, 3, 12, tzinfo=timezone.utc)
STEM = "2030-03-12-standing"


def configure(home, ref=REF, *, standing_class=True, state="onboarded"):
    """Write the approved class and interface of a made-up specialist."""
    folder = store.class_dir(home, NAME)
    if not folder.exists():
        shutil.copytree(ROOT / "core" / "examples" / "specialists" / NAME, folder)
    path = store.class_manifest(home, NAME)
    if standing_class:
        path.write_text(path.read_text().replace('"on-demand"', '"standing"'))
    cls = manifest.load(folder).specialist
    assert cls is not None
    record = {
        "version": 1,
        "class": NAME,
        "state": "onboarded",
        "approved": {
            "by": "owner",
            "at": AT.isoformat(),
            "attention": "card",
        },
    }
    store.class_onboarding(home, NAME).write_text(json.dumps({**record, "class_sha": cls.class_sha}))
    dest = store.interface_dir(home, ref, NAME)
    shutil.copytree(store.class_interface_sample(home, NAME), dest)
    snapshot = interface.load(home, ref, cls)
    store.instance_onboarding(home, ref, NAME).write_text(
        json.dumps(
            {
                **record,
                "home": ref.label,
                "state": state,
                "task": "briefs/card.md",
                "check": {"ok": True, "class_sha": cls.class_sha, "interface_sha": snapshot.interface_sha},
            }
        )
    )
    return dest / "brand" / "brand.toml"


class StandingTest(Base):
    def setUp(self):
        super().setUp()
        self.write('launcher = "claude"\n[parts]\nblog = "printf blog"\n')
        self.ctx = standing.LaunchContext(ROOT, self.home, {}, AT)
        self.hub_dir = self.home / "hub"
        with patch.dict("os.environ", {"HOME": str(self.home), "COS_HUB_DIR": str(self.hub_dir)}, clear=True):
            _ = self.cos.place
        self.addCleanup(patch.stopall)
        patch.object(self.cos, "standing_context", return_value=self.ctx).start()
        patch.object(cos, "pass_channels_warning", return_value="passed").start()

    def prepare(self, name=STEM, ref=REF, *, inputs=True):
        folder = store.job_dir(self.home, ref, NAME, name)
        folder.mkdir(parents=True)
        (folder / "brief.md").write_text("Make a card for Ann.")
        (folder / "message.md").write_text("Welcome, Ann!")
        if inputs:
            (folder / "inputs.toml").write_text('[inputs]\nto = "Ann"\nmessage = "message.md"\n')
        return folder

    def test_run_status_stop_restart_and_job_metadata(self):
        configure(self.home)
        folder = self.prepare()
        self.prepare(f"{STEM}-2")
        self.assertEqual(self.cos.run("shop", [NAME]), 0, self.output())
        self.assertEqual(self.herdr.tabs("shop"), [NAME])
        self.assertEqual(self.cos.run("shop", [NAME]), 0)
        self.assertEqual(self.cos.status("shop"), 0)
        self.assertIn("running  specialist", self.output())
        self.assertEqual(self.cos.status(None), 0)
        self.assertIn("1/2 running (card)", self.output())
        record = json.loads((folder / "job.json").read_text())
        self.assertEqual(record["state"], "open")
        argv = self.herdr.tab_argv("shop", NAME)
        self.assertIn("--strict-mcp-config", argv)
        settings = Path(next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--settings=")))
        self.assertEqual(json.loads(settings.read_text())["env"]["COS_JOB"], STEM)
        self.assertIn(("shop", NAME), standing.tracked(self.home))
        self.herdr.working.add(NAME)
        self.assertEqual(self.cos.restart("shop", [NAME]), 1)
        self.assertEqual(self.cos.stop("shop", [NAME]), 1)
        first = self.herdr.snapshot().tab("shop", NAME)["id"]
        self.assertEqual(self.cos.restart("shop", [NAME], force=True), 0, self.output())
        self.assertNotEqual(self.herdr.snapshot().tab("shop", NAME)["id"], first)
        self.assertTrue(store.job_record(self.home, REF, NAME, f"{STEM}-2").is_file())
        self.assertEqual(self.cos.stop("shop", [NAME], force=True), 0)
        self.assertEqual(self.cos.stop("shop", [NAME]), 0)
        self.assertEqual(standing.tracked(self.home), {})
        self.assertEqual(self.herdr.tabs("shop"), [])

    def test_refusals_do_not_touch_herdr(self):
        brand = configure(self.home)
        self.prepare(inputs=False)
        self.assertEqual(self.cos.run("shop", [NAME]), 1)
        self.assertIn("needs input 'to'", self.output())
        brand.unlink()
        self.assertEqual(self.cos.run("shop", [NAME]), 1)
        self.assertIn("brand/brand.toml missing. See briefs/card.md", self.output())
        self.assertEqual(self.cos.restart("shop", [NAME], session="card"), 1)
        self.assertIn("omit --session", self.output())
        self.assertEqual(self.herdr.calls, [])

    def test_namesake_tab_is_not_closed_or_counted(self):
        configure(self.home)
        self.prepare()
        self.herdr.add_space("shop", NAME)
        self.assertEqual(self.cos.run("shop", [NAME]), 1)
        self.assertEqual(self.cos.stop("shop", [NAME]), 1)
        self.assertEqual(self.cos.restart("shop", [NAME]), 1)
        self.assertEqual(self.herdr.calls, [])

    def test_restart_dead_instance_and_refuse_missing_new_brief_before_close(self):
        configure(self.home)
        self.prepare()
        self.assertEqual(self.cos.run("shop", [NAME]), 0)
        first = self.herdr.snapshot().tab("shop", NAME)["id"]
        self.assertEqual(self.cos.restart("shop", [NAME]), 1)
        self.assertEqual(self.herdr.snapshot().tab("shop", NAME)["id"], first)
        self.prepare(f"{STEM}-2")
        self.herdr.dead.add(first)
        self.assertEqual(self.cos.run("shop", [NAME]), 0, self.output())
        self.assertNotEqual(self.herdr.snapshot().tab("shop", NAME)["id"], first)

    def test_profile_and_collisions(self):
        configure(self.home)
        self.write('[profiles]\ndefault = ["card"]\n')
        self.assertEqual(standing.load(self.home, "shop").words([]), [NAME])
        self.write('[parts]\ncard = "printf card"\n')
        self.assertIn("already reserved", standing.load(self.home, "shop").problems[0])
        self.assertTrue(standing.load(self.home, "..").problems)

    def test_owner_uses_manager_space_and_no_listener(self):
        ref = store.HomeRef.owner()
        configure(self.home, ref)
        self.prepare(ref=ref)
        self.assertEqual(standing.names(self.home), ["owner", "shop"])
        self.assertEqual(self.cos.run("owner", [NAME]), 1)
        self.assertIn("manager's space is not open", self.output())
        self.herdr.add_space(cos.hub.MANAGER_SPACE, cos.hub.MANAGER_TAB)
        (self.home / "manager.toml").write_text('[specialists]\nlauncher = "claude"\n')
        self.assertEqual(self.cos.run("owner", [NAME]), 0, self.output())
        self.assertEqual(registry.listeners(self.home), ())
        self.assertEqual(self.herdr.tabs(cos.hub.MANAGER_SPACE), [cos.hub.MANAGER_TAB, NAME])

    def test_parked_instance_counts_as_running(self):
        configure(self.home)
        self.prepare()
        self.herdr.add_space("shop", "blog")
        self.assertEqual(self.cos.run("shop", [NAME]), 0)
        tab = self.herdr.snapshot().tab("shop", NAME)
        terminal = tab["terminals"][0]["terminal"]
        self.herdr.spaces[0]["tabs"][1]["name"] = "discussion"
        self.herdr.label(
            terminal,
            {
                "attention.name": NAME,
                "attention.space_name": "shop",
                "attention.tab": "old-tab",
            },
        )
        self.assertEqual(self.cos.status("shop"), 0)
        self.assertIn("below an Attention item", self.output())

    def test_no_herdr_or_launcher_refuses_standing_start(self):
        configure(self.home)
        self.prepare()
        with patch.object(self.herdr, "available", return_value=False):
            self.assertEqual(self.cos.status("shop"), 0)
            self.assertIn("no Herdr to look in", self.output())
            self.assertEqual(self.cos.stop("shop", [NAME]), 1)
            self.assertEqual(self.cos.restart("shop", [NAME]), 1)
        self.write('[parts]\nblog = "printf blog"\n')
        self.assertEqual(self.cos.run("shop", [NAME]), 1)
        self.assertIn("set launcher in initiative.toml", self.output())
        self.assertEqual(self.herdr.calls, [])

    def test_timed_restart_and_missing_harness_keeps_watchdog_expectation(self):
        configure(self.home)
        self.prepare()
        self.assertEqual(self.cos.run("shop", [NAME]), 0)
        self.prepare(f"{STEM}-2")
        with (
            patch.object(self.cos, "wait_quiet") as wait,
            patch.object(self.cos, "start_claude", return_value=(False, "the harness did not start")),
        ):
            self.assertEqual(self.cos.restart("shop", [NAME], when_idle=True), 1)
            wait.assert_called_once()
        self.assertIn("the harness did not start", self.output())
        self.assertIn(("shop", NAME), standing.tracked(self.home))
        self.assertEqual(self.herdr.tabs("shop"), [])
        self.assertEqual(self.cos.run("shop", [NAME]), 0)

    def test_existing_tab_not_in_its_own_space_is_not_replaced(self):
        configure(self.home)
        self.prepare()
        self.assertEqual(self.cos.run("shop", [NAME]), 0)
        self.herdr.spaces[0]["name"] = "blog"
        self.assertEqual(self.cos.run("shop", [NAME]), 1)
        self.assertEqual(self.cos.stop("shop", [NAME]), 1)
        self.assertIn("not in its own tab", self.output())
        self.assertEqual(self.herdr.tabs("blog"), [NAME])
