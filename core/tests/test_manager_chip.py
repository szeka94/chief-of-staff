"""The manager chip (core/herdr/manager-chip/main.js) under Node, with stand-ins for Herdr's modules
and a clock the scenarios move (manager_chip/harness.mjs); and its link into Herdr's mods
(core/lib/manager_chip.py). The Node part is skipped without node.
Run: python3 -m pytest -q core/tests/test_manager_chip.py"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import attention
import manager_chip

HARNESS = Path(__file__).resolve().parent / "manager_chip" / "harness.mjs"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node isn't on PATH: the chip's tests run main.js under Node")
class Chip(unittest.TestCase):
    """Each scenario: what Herdr lists, what cos answers, the clock moved, buttons clicked."""

    seen: dict

    @classmethod
    def setUpClass(cls) -> None:
        r = subprocess.run([NODE, str(HARNESS)], capture_output=True, text=True, timeout=120, check=False)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.seen = json.loads(r.stdout)

    def test_no_task_used_a_stale_context(self) -> None:
        self.assertEqual(self.seen["errors"], [])

    def test_a_running_manager_shows_its_status_and_a_click_shows_its_tab(self) -> None:
        alive = self.seen["alive"]
        self.assertEqual(alive["face"], {"kind": "alive", "status": "working", "terminal": "t1"})
        self.assertEqual(alive["runs"], [["agent.focus", {"terminal": "t1"}]])
        self.assertEqual(alive["asks"], 0)  # Herdr says it runs: cos isn't asked

    def test_a_manager_its_hub_labelled_counts_wherever_it_is(self) -> None:
        self.assertEqual(self.seen["labelled"]["face"], {"kind": "alive", "status": "blocked", "terminal": "t9"})

    def test_a_label_without_an_agent_is_not_a_running_manager(self) -> None:
        self.assertEqual(self.seen["labelled-shell"]["face"], {"kind": "waiting"})

    def test_in_the_sidebar_it_is_the_manager_s_row(self) -> None:
        shown = self.seen["sidebar-alive"]
        self.assertEqual(shown["face"]["kind"], "alive")
        self.assertIn("manager-chip-block", shown["ids"])
        self.assertIn("manager-chip-row", shown["ids"])
        self.assertEqual(shown["runs"], [["agent.focus", {"terminal": "t1"}]])

    def test_in_the_sidebar_gone_it_offers_start(self) -> None:
        shown = self.seen["sidebar-start"]
        self.assertEqual(shown["face"], {"kind": "start"})
        self.assertIn("manager-chip-start", shown["ids"])
        self.assertEqual(shown["starts"], 1)

    def test_in_a_folded_sidebar_it_is_the_crown(self) -> None:
        shown = self.seen["sidebar-rail"]
        self.assertNotIn("manager-chip-row", shown["ids"])
        self.assertEqual(shown["runs"], [["agent.focus", {"terminal": "t1"}]])

    def test_gone_for_a_few_seconds_shows_no_button(self) -> None:
        self.assertEqual(self.seen["gone-briefly"]["face"], {"kind": "waiting"})
        self.assertNotIn("manager-chip-start", self.seen["gone-briefly"]["ids"])

    def test_gone_a_while_offers_start_and_one_click_starts_once(self) -> None:
        run = self.seen["gone-then-start"]
        self.assertEqual(run["before"]["face"], {"kind": "start"})
        self.assertEqual(run["starting"]["face"]["kind"], "starting")
        self.assertEqual(run["line"], "👑 manager: starting a fresh session")
        self.assertEqual(run["after"]["face"]["kind"], "alive")
        self.assertEqual(run["starts"], 1)  # clicked twice

    def test_a_restart_under_way_never_offers_a_second_manager(self) -> None:
        gap = self.seen["restart-gap"]
        self.assertEqual(gap["face"]["kind"], "starting")
        self.assertEqual(gap["starts"], 0)

    def test_a_failed_start_says_why_and_offers_retry_and_its_log(self) -> None:
        failed = self.seen["failed"]
        self.assertEqual(failed["face"]["why"], "its terminal runs zsh")
        self.assertEqual(failed["ids"][1:], ["manager-chip-failed", "manager-chip-retry", "manager-chip-log"])
        self.assertEqual(failed["opened"], [["xdg-open", "/hub/restart/manager.log"]])
        self.assertEqual(failed["starts"], 1)

    def test_a_refused_start_command_says_cos_s_words(self) -> None:
        self.assertEqual(self.seen["start-refused"]["face"]["kind"], "failed")
        self.assertIn("invalid choice: 'start'", self.seen["start-refused"]["face"]["why"])

    def test_no_manager_two_minutes_after_the_click_is_a_failure(self) -> None:
        self.assertEqual(self.seen["never-came-up"]["face"]["why"], "no manager came up in 2 minutes")

    def test_the_home_comes_from_herdr_s_cos_home_file(self) -> None:
        self.assertEqual(self.seen["pointer"]["cos"], "/srv/ann-manager/core/bin/cos.py")

    def test_without_a_home_it_says_so_and_asks_nothing(self) -> None:
        unlinked = self.seen["unlinked"]
        self.assertEqual(unlinked["face"]["kind"], "unknown")
        self.assertIn("install-mod", unlinked["face"]["why"])
        self.assertEqual(unlinked["asks"], 0)


class Link(unittest.TestCase):
    """mods/manager-chip, linked by Attention's install-mod."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.mods = Path(tmp.name) / "herdr" / "mods"
        self.mods.mkdir(parents=True)

    def test_linked_once_then_reloaded(self) -> None:
        self.assertIn("linked", manager_chip.link(self.home, self.mods))
        self.assertEqual((self.mods / "manager-chip").readlink(), self.home / "core/herdr/manager-chip")
        self.assertIn("already; reloaded", manager_chip.link(self.home, self.mods))

    def test_another_checkout_s_chip_is_repointed(self) -> None:
        (self.mods / "manager-chip").symlink_to(Path("/old/clone/core/herdr/manager-chip"))
        self.assertIn("linked", manager_chip.link(self.home, self.mods))
        self.assertEqual((self.mods / "manager-chip").readlink(), self.home / "core/herdr/manager-chip")

    def test_something_else_of_that_name_is_left_alone(self) -> None:
        (self.mods / "manager-chip").symlink_to(Path("/elsewhere/mine"))
        self.assertIn("left it alone", manager_chip.link(self.home, self.mods))
        self.assertEqual((self.mods / "manager-chip").readlink(), Path("/elsewhere/mine"))
        (self.mods / "manager-chip").unlink()
        (self.mods / "manager-chip").mkdir()
        self.assertIn("a folder of its own", manager_chip.link(self.home, self.mods))

    def test_attention_s_install_mod_links_it_too(self) -> None:
        said = attention.install_mod(self.home, self.mods / "attention")
        self.assertIn("manager-chip", said)
        self.assertEqual((self.mods / "manager-chip").readlink(), self.home / "core/herdr/manager-chip")
