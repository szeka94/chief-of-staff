"""The window's Specialists section: its mod (core/herdr/specialists/main.js) under Node with the
chip's stand-ins (manager_chip/specialists.mjs), what `specialist.py list --json` tells it, and its
place in the sidebar (core/lib/sidebar.py). The Node part is skipped without node.
Run: python3 -m pytest -q core/tests/test_specialists_mod.py"""

from __future__ import annotations

import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))
sys.path.insert(0, str(ROOT / "core" / "bin"))

import specialist

import hub
import sidebar
from specialists import interface, listing, manifest, registry, store

HARNESS = Path(__file__).resolve().parent / "manager_chip" / "specialists.mjs"
NODE = shutil.which("node")
EXAMPLES = ROOT / "core" / "examples" / "specialists"


@unittest.skipUnless(NODE, "node isn't on PATH: the section's tests run main.js under Node")
class Section(unittest.TestCase):
    seen: dict

    @classmethod
    def setUpClass(cls) -> None:
        r = subprocess.run([NODE, str(HARNESS)], capture_output=True, text=True, timeout=120, check=False)
        if r.returncode != 0:
            raise AssertionError(r.stderr)
        cls.seen = json.loads(r.stdout)

    def test_nothing_failed(self) -> None:
        self.assertEqual(self.seen["errors"], [])

    def test_folded_at_first_it_shows_its_heading_and_how_many(self) -> None:
        folded = self.seen["folded"]
        self.assertEqual(folded["ids"], ["specialists-heading"])
        self.assertEqual(folded["texts"], ["▸", "Specialists", "4"])
        self.assertEqual(folded["asked"], ["/cos/core/bin/specialist.py --home /cos list --json --space s1"])

    def test_open_each_class_says_what_it_takes_in_the_space_shown(self) -> None:
        seen = self.seen["open"]
        self.assertIn("specialist-run-card", seen["ids"])
        self.assertIn("specialist-attention-notes", seen["ids"])
        for words in ("Makes a card.", "Open in Attention", "Needs setup", "Not approved"):
            self.assertIn(words, seen["texts"])
        self.assertFalse([i for i in seen["ids"] if i.startswith("specialist-run-") and i != "specialist-run-card"])

    def test_a_space_that_is_no_initiative_s_has_no_buttons(self) -> None:
        seen = self.seen["nowhere"]
        self.assertIn("Show an initiative's space to run one.", seen["texts"])
        self.assertFalse([i for i in seen["ids"] if i.startswith(("specialist-run-", "specialist-attention-"))])

    def test_run_opens_a_job_in_that_home_and_says_a_refusal(self) -> None:
        run = self.seen["run"]
        self.assertEqual(run["asked"][1], "/cos/core/bin/specialist.py --home /cos open shop card --json")
        self.assertEqual(run["asked"][2], "/cos/core/bin/specialist.py --home /cos list --json --space s1")
        self.assertNotIn("card is unavailable for shop", run["first"])
        self.assertIn("card is unavailable for shop", run["after"])
        self.assertEqual(run["runs"], [["attention.toggle", None]])

    def test_set_up_writes_what_a_home_lacks_and_show_goes_to_its_tab(self) -> None:
        setup = self.seen["setup"]
        self.assertIn("Set up", setup["before"]["texts"])
        self.assertIn("specialist-resetup-card", setup["before"]["ids"])
        self.assertIn("specialist-run-card", setup["before"]["ids"])
        self.assertEqual(
            setup["asked"],
            [
                "/cos/core/bin/specialist.py --home /cos open shop video --json --setup",
                "/cos/core/bin/specialist.py --home /cos open shop card --json --setup",
            ],
        )
        self.assertIn("Setting up…", setup["during"]["texts"])
        self.assertIn("specialist-run-card", setup["during"]["ids"], "card's setup runs in another space")
        self.assertEqual(setup["runs"], [["tab.select", {"id": "tb9"}]])

    def test_the_heading_and_the_palette_open_and_fold_it(self) -> None:
        toggle = self.seen["toggle"]
        self.assertEqual(toggle["opened"], {"specialists.open": True})
        self.assertEqual(toggle["shared"], {"specialists.open": False})
        self.assertEqual(
            toggle["runs"],
            [
                ["layout.resize", {"id": sidebar.SPECIALISTS, "weight": 1}],
                ["layout.resize", {"id": sidebar.SPECIALISTS, "px": sidebar.FOLDED_PX}],
            ],
        )

    def test_without_cos_it_says_why_and_folded_it_is_a_mark(self) -> None:
        self.assertIn("no manager home", self.seen["broken"]["texts"])
        self.assertEqual(self.seen["rail"]["ids"], ["specialists-rail"])

    def test_the_tip_says_what_is_missing_and_where_else_it_is_ready(self) -> None:
        tips = self.seen["tips"]
        self.assertEqual(tips["card"], "Makes a card.\nReady in: blog")
        self.assertEqual(
            tips["stamp"],
            "Stamps a document.\ndocs/stamp.txt missing\nBrief: briefs/stamp.md\nReady in: blog\n"
            "Adds its skills to the sessions of the homes it is ready in.",
        )


class Rows(unittest.TestCase):
    """What `specialist.py list --json` says of each class."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        for name in ("card", "stamp", "doctor"):
            shutil.copytree(EXAMPLES / name, store.class_dir(self.home, name))
        for name in ("shop", "blog"):
            (self.home / "initiatives" / name).mkdir(parents=True)
            (self.home / "initiatives" / name / "initiative.toml").touch()
        self.runner = mock.Mock(return_value=interface.CheckResult(True, "ok"))
        self.run = registry.Run(self.runner, "2030-03-11T09:15:00", self.home)

    def approve(self, name: str) -> None:
        cls = manifest.load(store.class_dir(self.home, name)).specialist
        assert cls is not None
        approved = {"by": "owner", "at": "2030-03-11", "attention": name}
        record = {"version": 1, "class": name, "state": "onboarded", "class_sha": cls.class_sha, "approved": approved}
        store.class_onboarding(self.home, name).write_text(json.dumps(record), encoding="utf-8")

    def cli(self, *args: str) -> dict:
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(specialist.interface, "run_process", self.runner):
            specialist.main(["--home", str(self.home), "list", "--json", *args])
        return json.loads(out.getvalue())

    def test_each_class_its_state_in_one_home_and_where_it_is_ready(self) -> None:
        self.approve("card")
        self.approve("doctor")
        shutil.copytree(
            store.class_interface_sample(self.home, "card"),
            store.interface_dir(self.home, store.HomeRef("blog"), "card"),
        )
        registry.availability(self.home, store.HomeRef("blog"), "card", run_check=self.run)
        rows = {r["name"]: r for r in listing.rows(self.home, store.HomeRef("shop"), run=self.run, user_home=self.home)}
        self.assertEqual(
            {name: (r["kind"], r["state"], r["action"]) for name, r in rows.items()},
            {
                "card": ("job", "setup", "setup"),
                "doctor": ("background", "ready", ""),
                "stamp": ("skills", "class", ""),
            },
        )
        self.assertEqual(rows["card"]["ready_in"], ["blog"])
        self.assertEqual(rows["card"]["reason"], "brand/brand.toml missing")
        self.assertEqual(rows["doctor"]["ready_in"], ["shop"], "the list's own check enabled shop; others aren't run")
        shutil.copytree(
            store.class_interface_sample(self.home, "card"),
            store.interface_dir(self.home, store.HomeRef("shop"), "card"),
        )
        answer = self.cli("--target", "shop")
        self.assertEqual((answer["home"], answer["space"]), ("shop", ""))
        self.assertEqual(
            {r["name"]: r["action"] for r in answer["classes"]}, {"card": "run", "doctor": "", "stamp": ""}
        )

    def test_a_class_with_a_setup_skill_offers_set_up_where_it_lacks_something(self) -> None:
        self.approve("card")
        card = next(r for r in self.cli("--target", "shop")["classes"] if r["name"] == "card")
        self.assertEqual((card["state"], card["action"], card["setup"]), ("setup", "setup", True))
        self.runner.return_value = interface.CheckResult(False, "the brand has no name")
        shutil.copytree(
            store.class_interface_sample(self.home, "card"),
            store.interface_dir(self.home, store.HomeRef("shop"), "card"),
        )
        card = next(r for r in self.cli("--target", "shop")["classes"] if r["name"] == "card")
        self.assertEqual((card["state"], card["reason"], card["action"]), ("check", "the brand has no name", "setup"))

    def test_a_space_is_its_initiative_s_and_the_manager_s_the_owner_s(self) -> None:
        rows = [
            {"id": "s0", "name": hub.MANAGER_SPACE, "initiative": "", "own": False},
            {"id": "s1", "name": "shop-ticket-42", "initiative": "shop", "own": False},
            {"id": "s2", "name": "scratch", "initiative": "", "own": False},
        ]
        with mock.patch.object(hub, "space_owners", return_value=rows), mock.patch("herdr.Herdr"):
            homes = [self.cli("--space", space)["home"] for space in ("s0", "s1", "s2", "gone")]
        self.assertEqual(homes, ["owner", "shop", "", ""])
        self.assertEqual(self.cli()["home"], "")
        self.assertEqual([r["state"] for r in self.cli()["classes"]], ["", "", ""])

    def test_without_herdr_it_says_why(self) -> None:
        with (
            mock.patch.object(hub, "space_owners", side_effect=hub.HerdrError("hc isn't answering")),
            mock.patch("herdr.Herdr"),
        ):
            self.assertEqual(self.cli("--space", "s1"), {"error": "hc isn't answering"})


class Layout(unittest.TestCase):
    def test_the_section_goes_under_the_initiatives_folded_once(self) -> None:
        tree = {
            "id": "root",
            "children": [
                {
                    "id": "lists",
                    "type": "column",
                    "children": [{"id": sidebar.MANAGER}, {"id": sidebar.SPACES}, {"id": "attention-section"}],
                }
            ],
        }
        self.assertTrue(sidebar.add_specialists(tree))
        self.assertFalse(sidebar.add_specialists(tree))
        ids = [c["id"] for c in tree["children"][0]["children"]]
        self.assertEqual(ids, [sidebar.MANAGER, sidebar.SPACES, sidebar.SPECIALISTS, "attention-section"])
        block = tree["children"][0]["children"][2]
        self.assertEqual((block["size"], block["content"]), ({"px": sidebar.FOLDED_PX}, {"mod": "specialists"}))
        self.assertFalse(sidebar.add_specialists({"id": "root", "children": []}))

    def test_install_layout_brings_an_older_layout_up_to_date(self) -> None:
        tree = {
            "id": "root",
            "children": [
                {
                    "id": "lists",
                    "type": "column",
                    "children": [
                        {"id": sidebar.SPACES, "content": {"mod": "initiatives"}},
                        {"id": "attention-section"},
                    ],
                }
            ],
        }
        self.assertIn("added the Specialists section under the Initiatives", attention_cli().bring_up_to_date(tree))

    def test_install_mod_links_the_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home, mods = Path(tmp) / "home", Path(tmp) / "herdr" / "mods"
            sidebar.link(home, mods)
            self.assertEqual((mods / "specialists").readlink(), home / "core" / "herdr" / "specialists")


def attention_cli():
    """core/bin/attention.py, where install-layout lives."""
    spec = importlib.util.spec_from_file_location("attention_cli", ROOT / "core" / "bin" / "attention.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
