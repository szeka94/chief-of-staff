"""Call the specialist command in-process against a throwaway owner home."""

from __future__ import annotations

import io
import shutil
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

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
        code, text, err = self.cli("check", "stamp", "owner")
        self.assertEqual((code, err), (0, ""))
        item = self.item("stamp-owner", text.splitlines()[-1])
        self.assertEqual(self.cli("approve", "stamp", "owner", "--attention", item)[0], 0)
        self.assertEqual(self.cli("status", "stamp", "owner")[0], 0)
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
