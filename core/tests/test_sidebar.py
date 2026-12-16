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
