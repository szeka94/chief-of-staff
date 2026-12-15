"""Exercise loop configuration, probes and the state machine without a live stack."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import loops


class LoopRules(unittest.TestCase):
    def test_configuration(self):
        entries, problems = loops.parse({"shop": {"socket": "shop.sock"}, "blog": {"check": "printf 'running'"}})
        self.assertEqual(problems, [])
        self.assertEqual(entries["shop"].waiting_after, 60)
        self.assertEqual(entries["blog"].check, ("printf", "running"))
        self.assertEqual(loops.parse([])[1], ["loops must be a table"])
        for raw, fragment in (
            ({"-shop": {}}, "do not start with -"),
            ({"shop": []}, "must be a table"),
            ({"shop": {"socket": ""}}, "nonempty string"),
            ({"shop": {"socket": "shop.sock", "gate": "-blog"}}, "process name"),
            ({"shop": {"socket": "shop.sock", "waiting_after": True}}, "positive number"),
            ({"shop": {"socket": "shop.sock", "check": "shop"}}, "cannot be combined"),
            ({"shop": {"socket": "shop.sock", "blog": 1}}, "unknown keys"),
            ({"shop": {"check": "'"}}, "No closing quotation"),
        ):
            with self.subTest(raw=raw):
                entries, [problem] = loops.parse(raw)
                self.assertEqual(entries, {})
                self.assertIn(fragment, problem)

    def test_baseline_transitions_and_quiet_stop(self):
        memory = {"issue": "", "starting_since": None}
        for status, kind in (
            ("running", ""),
            ("waiting", "loop_waiting"),
            ("starting", ""),
            ("waiting", ""),
            ("off", "loop_off"),
            ("off", ""),
            ("starting", ""),
            ("running", "loop_back"),
            ("off", "loop_off"),
            ("disabled", ""),
            ("running", ""),
        ):
            got, memory = loops.change(status, memory, now=100, waiting_after=5)
            self.assertEqual(got, kind, status)

    def test_starting_has_a_grace_period(self):
        memory = {"issue": "", "starting_since": None}
        for now, kind in ((100, ""), (104, ""), (105, "loop_waiting"), (200, "")):
            got, memory = loops.change("starting", memory, now=now, waiting_after=5)
            self.assertEqual(got, kind)


class LoopProbes(unittest.TestCase):
    def test_intended_stop_order_and_shared_stack_snapshot(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            loop = loops.Loop(socket="shop.sock", gate="shop-secrets")
            rows = '[{"name":"shop","status":"Disabled"},{"name":"blog","status":"Error"}]'
            with patch.object(loops.subprocess, "run") as run:
                run.return_value = subprocess.CompletedProcess([], 1, "", "connection refused")
                self.assertEqual(loops.Probes(home, {}).status("shop", loop), "down")
                self.assertEqual(run.call_count, 1)
                run.reset_mock()
                run.side_effect = [
                    subprocess.CompletedProcess([], 0, rows, ""),
                    subprocess.CompletedProcess([], 0, "started\n[stop] leaving\n", ""),
                ]
                probes = loops.Probes(home, {})
                self.assertEqual(probes.status("shop", loop), "disabled")
                self.assertEqual(run.call_count, 1)
                self.assertEqual(probes.status("blog", loop), "stopped")
                self.assertEqual(run.call_count, 2)
                self.assertEqual(run.call_args.args[0][-5:], ["process", "logs", "blog", "--tail", "1"])

    def test_other_process_list_errors_are_not_intended_stops(self):
        with TemporaryDirectory() as folder, patch.object(loops.subprocess, "run") as run:
            home = Path(folder)
            (home / "shop.sock").touch()
            run.return_value = subprocess.CompletedProcess([], 1, "", "unknown flag")
            with self.assertRaisesRegex(RuntimeError, "could not list"):
                loops.Probes(home, {}).status("shop", loops.Loop(socket="shop.sock"))

    def test_check_accepts_only_success_with_a_single_state(self):
        with TemporaryDirectory() as folder, patch.object(loops.subprocess, "run") as run:
            probes = loops.Probes(Path(folder), {"HOME": folder})
            entry = loops.Loop(check=("shop-check",))
            for status in ("running", "starting", "waiting", "off", "stopped", "down", "disabled"):
                run.return_value = subprocess.CompletedProcess([], 0, f"{status}\n", "")
                self.assertEqual(probes.status("shop", entry), status)
            for code, output in ((0, "waiting\nwaiting"), (1, "off"), (0, "unknown")):
                run.return_value = subprocess.CompletedProcess([], code, output, "")
                with self.assertRaisesRegex(ValueError, "single known state"):
                    probes.status("shop", entry)
            self.assertEqual(run.call_args.kwargs["env"], {"HOME": folder})
            self.assertEqual(run.call_args.kwargs["cwd"], Path(folder))
            self.assertGreater(run.call_args.kwargs["timeout"], 0)
