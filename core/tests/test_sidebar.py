"""The window's sidebar: the Initiatives list (core/herdr/initiatives/main.js) under Node with the
chip's stand-ins (manager_chip/sidebar.mjs), whose spaces it nests (hub.space_owners, `cos spaces`),
and its link (core/lib/sidebar.py). The Node part is skipped without node.
Run: python3 -m pytest -q core/tests/test_sidebar.py"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

from test_cos import Base

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))

import hub
import sidebar
from commands import spaces as spaces_command

HARNESS = Path(__file__).resolve().parent / "manager_chip" / "sidebar.mjs"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node isn't on PATH: the list's tests run main.js under Node")
class InitiativesList(unittest.TestCase):
    seen: dict

    @classmethod
    def setUpClass(cls) -> None:
        r = subprocess.run([NODE, str(HARNESS)], capture_output=True, text=True, timeout=120, check=False)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.seen = json.loads(r.stdout)

    def test_nothing_failed(self) -> None:
        self.assertEqual(self.seen["errors"], [])

    def test_every_space_but_the_manager_s_under_initiatives(self) -> None:
        flat = self.seen["flat"]
        rows = [i for i in flat["ids"] if i.startswith("initiative-")]
        self.assertEqual(rows, ["initiative-s1", "initiative-s2", "initiative-s3", "initiative-s4"])
        self.assertIn("Initiatives", flat["texts"])
        self.assertIn("needs you", flat["texts"])  # shop: an agent there waits on the owner
        self.assertNotIn("manager", " ".join(flat["texts"]))

    def test_a_ticket_s_space_sits_under_its_initiative(self) -> None:
        nested = self.seen["nested"]
        rows = [i for i in nested["ids"] if i.startswith("initiative-")]
        self.assertEqual(rows, ["initiative-s1", "initiative-s3", "initiative-s2", "initiative-s4"])
        self.assertEqual(nested["asked"], ["/cos/core/bin/cos.py spaces --json"])

    def test_an_orphan_stands_alone(self) -> None:
        self.assertEqual(self.seen["arrange"], [["s2", False], ["s3", False]])

    def test_the_manager_s_space_renamed_is_still_left_out(self) -> None:
        self.assertEqual([i for i in self.seen["labelled"]["ids"] if i.startswith("initiative-")], ["initiative-s1"])
        self.assertEqual(self.seen["without"], ["s1", "s2", "s3", "s4"])

    def test_a_click_shows_it_a_right_click_opens_herdr_s_menu(self) -> None:
        clicks = self.seen["clicks"]
        self.assertEqual(clicks["runs"], [["space.select", {"id": "s2"}], ["space.new", None]])
        self.assertEqual(
            clicks["overlays"],
            [
                {
                    "mod": "sheet-side",
                    "kind": "popup",
                    "width": 216,
                    "height": 260,
                    "props": {"menu": "space", "space": "s4"},
                }
            ],
        )

    def test_next_and_prev_step_through_the_list_and_wrap(self) -> None:
        keys = self.seen["keys"]
        self.assertEqual(keys["flat"], {"next": "s2", "prev": "s4", "lastNext": "s1", "firstPrev": "s4"})

    def test_from_the_manager_s_space_next_is_the_first_prev_the_last(self) -> None:
        self.assertEqual(self.seen["keys"]["fromManager"], {"next": "s1", "prev": "s4"})

    def test_a_ticket_s_space_comes_after_its_initiative(self) -> None:
        self.assertEqual(self.seen["keys"]["nested"], {"next": "s3", "nextNext": "s2", "prev": "s3"})

    def test_nowhere_to_go_selects_nothing(self) -> None:
        self.assertIsNone(self.seen["keys"]["alone"])
        self.assertIsNone(self.seen["keys"]["none"])

    def test_a_key_selects_the_space_and_others_are_ignored(self) -> None:
        # From the manager's space (s0): next is shop (s1); then, shop shown in the fake's fixed world
        # still reads s0 as shown, so prev is the last (s4); "toggle" isn't one of this list's.
        self.assertEqual(self.seen["keys"]["runs"], [["space.select", {"id": "s1"}], ["space.select", {"id": "s4"}]])

    def test_folded_it_draws_the_marks(self) -> None:
        rail = self.seen["rail"]
        self.assertNotIn("Initiatives", rail["texts"])
        self.assertEqual(len([i for i in rail["ids"] if i.startswith("initiative-")]), 4)


class SpaceOwners(Base):
    """Whose each space is, as the hub places its agents."""

    def setUp(self) -> None:
        super().setUp()
        self.write('folder = "FOLDER"\n')
        (self.home / "initiatives" / "blog").mkdir()
        self.herdr.add_space(hub.MANAGER_SPACE, "manager")
        self.herdr.add_space("shop", "manager")
        self.herdr.add_space("shop-ticket-42", "1", folder=str(self.folder / "src"))
        self.herdr.add_space("labelled", "1")
        self.herdr.add_space("scratch", "1", folder="/tmp")
        self.herdr.labels["t4"] = {"cos": "1", "cos.initiative": "blog"}

    def test_own_by_name_others_by_label_or_folder(self) -> None:
        rows = hub.space_owners(self.herdr, self.home)
        self.assertEqual(
            [(r["name"], r["initiative"], r["own"]) for r in rows],
            [
                (hub.MANAGER_SPACE, "", False),
                ("shop", "shop", True),
                ("shop-ticket-42", "shop", False),
                ("labelled", "blog", False),
                ("scratch", "", False),
            ],
        )
        self.assertEqual(rows[1]["id"], "sp-shop")

    def test_the_command_prints_them(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(spaces_command, "Herdr", return_value=self.herdr):
            self.assertEqual(spaces_command.run(Namespace(json=True), ROOT, self.home, out, err=err), 0)
        self.assertEqual([r["initiative"] for r in json.loads(out.getvalue())], ["", "shop", "shop", "blog", ""])
        out = io.StringIO()
        with mock.patch.object(spaces_command, "Herdr", return_value=self.herdr):
            spaces_command.run(Namespace(json=False), ROOT, self.home, out, err=err)
        self.assertIn("shop: shop (its own)\nshop-ticket-42: shop\n", out.getvalue())

    def test_without_herdr_it_says_why(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        broken = mock.Mock(snapshot=mock.Mock(side_effect=hub.HerdrError("hc isn't answering")))
        with mock.patch.object(spaces_command, "Herdr", return_value=broken):
            self.assertEqual(spaces_command.run(Namespace(json=True), ROOT, self.home, out, err=err), 1)
        self.assertEqual(json.loads(out.getvalue()), {"error": "hc isn't answering"})


class Link(unittest.TestCase):
    def test_install_mod_links_the_list_beside_the_chip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, mods = Path(tmp) / "home", Path(tmp) / "herdr" / "mods"
            self.assertIn("linked", sidebar.link(home, mods))
            self.assertEqual((mods / "initiatives").readlink(), home / "core" / "herdr" / "initiatives")
            self.assertIn("already", sidebar.link(home, mods))
            (mods / "initiatives").unlink()
            (mods / "initiatives").mkdir()
            self.assertIn("a folder of its own", sidebar.link(home, mods))

    def test_install_mod_adds_the_list_s_keys_without_replacing_the_owner_s(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, herdr = Path(tmp) / "home", Path(tmp) / "herdr"
            shutil.copytree(ROOT / "core" / "herdr" / "initiatives", home / "core" / "herdr" / "initiatives")
            (herdr / "mods").mkdir(parents=True)
            owner = {
                "global": {"ctrl-a shift-n": "space.next", "ctrl-a n": "tab.next"},
                "layout:attention": {"ctrl-`": "space-view.toggle", "alt-shift-p": "space.prev"},
            }
            (herdr / "keys.json").write_text(json.dumps(owner), encoding="utf-8")
            said = sidebar.link(home, herdr / "mods")
            keys = json.loads((herdr / "keys.json").read_text(encoding="utf-8"))
            self.assertEqual(keys["global"], owner["global"])  # his global keys stay
            self.assertEqual(keys["layout:attention"]["ctrl-`"], "space-view.toggle")
            self.assertEqual(keys["layout:attention"]["alt-shift-p"], "space.prev")  # bound already: kept
            self.assertEqual(keys["layout:attention"]["ctrl-a shift-n"], "initiatives.next")
            self.assertEqual(keys["layout:attention"]["ctrl-a shift-p"], "initiatives.prev")
            self.assertEqual(keys["layout:attention"]["ctrl-shift-pagedown"], "initiatives.next")
            self.assertNotIn("ctrl-a n", keys["layout:attention"])  # tab.next never leaves its space
            self.assertIn("layout:attention ctrl-a shift-n", said)
            self.assertNotIn("added", sidebar.link(home, herdr / "mods"))  # once is enough

    def test_keys_are_left_alone_when_the_list_isn_t_ours_or_the_file_isn_t_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, herdr = Path(tmp) / "home", Path(tmp) / "herdr"
            shutil.copytree(ROOT / "core" / "herdr" / "initiatives", home / "core" / "herdr" / "initiatives")
            (herdr / "mods" / "initiatives").mkdir(parents=True)
            sidebar.link(home, herdr / "mods")
            self.assertFalse((herdr / "keys.json").exists())
            (herdr / "mods" / "initiatives").rmdir()
            (herdr / "keys.json").write_text("{not json", encoding="utf-8")
            self.assertIn("isn't JSON", sidebar.link(home, herdr / "mods"))
            self.assertEqual((herdr / "keys.json").read_text(encoding="utf-8"), "{not json")
