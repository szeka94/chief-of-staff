"""Call the specialist command in-process against a throwaway owner home."""

from __future__ import annotations

import io
import json
import shutil
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "bin"))

import specialist

import attention
from specialists import store


class SpecialistCliTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        shutil.copytree(CORE / "examples" / "specialists" / "stamp", store.class_dir(self.home, "stamp"))
        self.ref = store.HomeRef.owner()

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = specialist.main(["--home", str(self.home), *args])
        return code, out.getvalue(), err.getvalue()

    def item(self, key, prompt):
        item_id = f"manager.{key}"
        queue = attention.queue_dir(self.home)
        path = queue / "closed" / f"{item_id}-20300311-091500.md"
        attention.write(
            path,
            {
                "key": key,
                "title": "Onboard stamp",
                "kind": "approve",
                "status": "answered",
                "decide": prompt,
                "decided_by": "owner",
                "answered_via": "panel",
                "answered": "2030-03-11T09:15:00",
                "answer": {"choice": "Approve"},
            },
            "Review the stamp class.",
        )
        return item_id

    def test_complete_flow_using_sample_and_home_check_program(self) -> None:
        self.assertEqual(self.cli("list"), (0, "stamp\n", ""))
        self.assertEqual(self.cli("status", "stamp")[0], 1)
        self.assertEqual(self.cli("approve", "stamp", "--attention", "manager.stamp")[0], 2)
        code, text, err = self.cli("dry-run", "stamp")
        self.assertEqual((code, err), (0, ""))
        item = self.item("stamp", text.splitlines()[-1])
        self.assertEqual(self.cli("approve", "stamp", "--attention", item)[0], 0)
        self.assertEqual(self.cli("onboard", "stamp", "owner", "--task", "briefs/stamp.md")[0], 0)
        self.assertIn("task: briefs/stamp.md", self.cli("status", "stamp", "owner")[1])
        self.assertEqual(self.cli("check", "stamp", "owner")[0], 1)
        shutil.copytree(
            store.class_interface_sample(self.home, "stamp"), store.interface_dir(self.home, self.ref, "stamp")
        )
        self.assertEqual(self.cli("check", "stamp", "owner"), (0, "Check exited with status 0.\n", ""))
        self.assertEqual(self.cli("status", "stamp", "owner")[0], 0)
        self.assertEqual(self.cli("approve", "stamp", "owner", "--attention", item)[0], 2)
        self.assertEqual(self.cli("suspend", "stamp", "owner")[0], 0)
        self.assertEqual(self.cli("status", "stamp", "owner")[0], 1)
        self.assertEqual(self.cli("check", "stamp", "owner")[0], 0)

    def test_help_and_required_approval_id(self) -> None:
        with redirect_stdout(io.StringIO()) as help_text, self.assertRaises(SystemExit) as help_exit:
            specialist.main(["--help"])
        self.assertEqual(help_exit.exception.code, 0)
        self.assertIn("dry-run", help_text.getvalue())
        with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit) as failed:
            specialist.main(["approve", "stamp"])
        self.assertEqual(failed.exception.code, 2)
        self.assertIn("--attention", error.getvalue())


class SpecialistOpenTests(unittest.TestCase):
    """The window's Run: the hub's open_agent as the manager, with the answer as JSON."""

    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        (self.home / "manager.toml").touch()

    def run_open(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = specialist.main(["--home", str(self.home), "open", *args, "--json"])
        return code, json.loads(out.getvalue())

    def test_open_passes_the_class_and_home_to_open_agent(self) -> None:
        import hubtools

        with mock.patch.object(hubtools, "Hub") as hub_class:
            hub_class.return_value.open_agent.return_value = "opened\njob: 2030-03-12-card"
            opened = {"ok": True, "message": "opened\njob: 2030-03-12-card"}
            self.assertEqual(self.run_open("shop", "card"), (0, opened))
            hub_class.return_value.open_agent.assert_called_with("shop", tab=None, task=None, specialist="card")
            self.assertEqual(hub_class.call_args.kwargs["role"], "manager")
            self.run_open("owner", "card", "--job", "2030-03-12-card", "--tab", "cards")
            hub_class.return_value.open_agent.assert_called_with(
                "", tab="cards", task=None, specialist="card", job="2030-03-12-card"
            )
            self.run_open("shop", "card", "--setup")
            hub_class.return_value.open_agent.assert_called_with("shop", specialist="card", setup=True)
            hub_class.return_value.open_agent.side_effect = hubtools.Refused("card is unavailable for shop")
            refused = {"ok": False, "message": "card is unavailable for shop"}
            self.assertEqual(self.run_open("shop", "card"), (1, refused))
