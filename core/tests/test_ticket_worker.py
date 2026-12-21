"""The ticket-worker bridge: prompts only once approved, and a journal a desk can read."""

from __future__ import annotations

import io
import json
import os
import runpy
import shutil
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from specialists import manifest, registry, store

EXAMPLE = CORE / "examples" / "specialists" / "ticket-worker"
SCRIPT = runpy.run_path(str(CORE / "bin" / "ticket_worker.py"), run_name="ticket_worker")
ISSUE = {
    "name": "Checkout total",
    "description_html": "<h2>Why</h2><p>Totals are wrong.</p><ul><li>one</li><li>two</li></ul>",
    "priority": "high",
    "updated_at": "2030-03-11T09:00:00Z",
}


class TicketWorkerTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        self.state = Path(temp.name) / "state"
        self.ref = store.HomeRef.for_initiative("shop")
        shutil.copytree(EXAMPLE, store.class_dir(self.home, "ticket-worker"))
        folder = store.interface_dir(self.home, self.ref, "ticket-worker")
        folder.mkdir(parents=True)
        (folder / "worker.json").write_text('{"skill": "work-ticket", "additional_skills": ["qa", "docs"]}')
        env = patch.dict(os.environ, {"XDG_STATE_HOME": str(self.state), "MANAGER_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, *argv: str, stdin: str = "") -> str:
        out = io.StringIO()
        with patch.object(sys, "stdin", io.StringIO(stdin)), redirect_stdout(out):
            SCRIPT["main"](list(argv))
        return out.getvalue()

    def approved(self, ok: bool = True) -> object:
        return patch.object(registry, "availability", return_value=registry.Availability(ok, "", ""))

    def test_example_class_loads_and_checks_its_sample(self) -> None:
        cls, problems = manifest.load(store.class_dir(self.home, "ticket-worker"))
        self.assertEqual(problems, [])
        assert cls is not None
        self.assertEqual((cls.mode, cls.skills, cls.interface.required), ("skills", ("run-ticket",), ("worker.json",)))
        load = runpy.run_path(str(EXAMPLE / "check.py"))["load_config"]
        self.assertEqual(load(EXAMPLE / "interface/sample/worker.json"), ("work-ticket", []))
        bad = self.home / "bad.json"
        for text in (
            '{"skill": "a"}',
            '{"skill": "A", "additional_skills": []}',
            '{"skill": "a", "additional_skills": ["a"]}',
        ):
            with self.subTest(text=text):
                bad.write_text(text)
                with self.assertRaises(ValueError):
                    load(bad)

    def test_unapproved_keeps_the_loops_own_invocation(self) -> None:
        with self.approved(False):
            out = self.run_cli("shop", "prepare", "SHOP-12", "main", "/work-ticket SHOP-12", stdin=json.dumps(ISSUE))
        self.assertEqual(out, "/work-ticket SHOP-12\n")
        [row] = json.loads(self.run_cli("shop", "list"))
        self.assertEqual((row["worker"], row["base"], row["stage"]), ("Project worker", "main", "handoff"))

    def test_approved_prompt_names_the_skills_and_the_assignment(self) -> None:
        with self.approved():
            out = self.run_cli("shop", "prepare", "SHOP-12", "main", "/work-ticket SHOP-12 --env local")
        self.assertIn("Apply these project skills when relevant: qa, docs.", out)
        self.assertTrue(out.endswith("Assignment: /work-ticket SHOP-12 --env local\n"))
        self.assertNotIn("\n", out.rstrip("\n"))

    def test_a_prompt_the_pane_cannot_quote_is_refused(self) -> None:
        worker = store.interface_dir(self.home, self.ref, "ticket-worker") / "worker.json"
        with self.approved(), self.assertRaisesRegex(ValueError, "pane launcher"):
            self.run_cli("shop", "prepare", "SHOP-1", "main", "/work-ticket it's")
        worker.write_text('{"skill": "work-ticket", "additional_skills": []}')
        with self.approved():
            self.assertTrue(
                self.run_cli("shop", "prepare", "SHOP-1", "main", "/work-ticket").endswith("/work-ticket\n")
            )

    def test_journal_keeps_text_last_event_and_last_handoff(self) -> None:
        self.run_cli("shop", "snapshot", "SHOP-7", stdin=json.dumps(ISSUE))
        with self.approved():
            self.run_cli("shop", "prepare", "SHOP-7", "feat/x", "/work-ticket SHOP-7", stdin='{"title": ""}')
        self.run_cli("shop", "result", "SHOP-7", "done")
        self.run_cli("shop", "result", "SHOP-8", "Bad Token!")
        rows = {r["ticket"]: r for r in json.loads(self.run_cli("shop", "list"))}
        seven = rows["SHOP-7"]
        self.assertEqual(seven["title"], "Checkout total")  # an empty title does not wipe what was seen
        self.assertEqual(seven["body"], "Why\nTotals are wrong.\n• one\n• two")
        self.assertEqual((seven["stage"], seven["value"]), ("result", "done"))
        self.assertEqual((seven["worker"], seven["base"]), ("Shared ticket worker", "feat/x"))
        self.assertEqual(rows["SHOP-8"]["value"], "unrecognized_result")
        self.assertTrue((self.state / "cos-ticket-workers/shop/tickets.db").exists())

    def test_list_without_a_journal_and_bad_identifiers(self) -> None:
        self.assertEqual(self.run_cli("shop", "list"), "[]\n")
        self.assertFalse((self.state / "cos-ticket-workers").exists())
        with self.assertRaisesRegex(ValueError, "ticket identifier"):
            self.run_cli("shop", "result", "../x", "done")

    def test_plain_title_and_body(self) -> None:
        fields = SCRIPT["ticket_fields"]({"title": "T", "body": "B", "priority": None, "updated_at": 3})
        self.assertEqual(fields, ("T", "B", "", "3"))


if __name__ == "__main__":
    unittest.main()
