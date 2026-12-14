"""Call the bus CLI in process, including its home and lock boundaries."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import signal
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, CORE / "bin" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bus_cli = _load("cos-bus")
cos_cli = _load("cos")


class CosBusTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        env = patch.dict(os.environ, {"HOME": str(self.home), "TZ": "Europe/London"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.toml = self.home / "manager.toml"
        self.toml.write_text('[signals]\nengine = "bus"\n', encoding="utf-8")

    def _main(self, *argv):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = bus_cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_home_before_and_after_command(self):
        rc, out, err = self._main(
            "--home",
            str(self.home),
            "emit",
            "--kind",
            "order",
            "--text",
            "An order",
            "--key",
            "one",
            "--fact",
            "initiative=shop",
        )
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out), {"id": "emit:one"})
        rc, out, err = self._main(
            "emit", "--home", str(self.home), "--kind", "order", "--text", "An order", "--key", "one"
        )
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out), {"duplicate": True})
        self.assertEqual(self._main("status", "--home", str(self.home)), (0, "{}\n", ""))

    def test_emit_allows_scoped_source_name(self):
        rc, out, err = self._main(
            "emit",
            "--home",
            str(self.home),
            "--kind",
            "order",
            "--text",
            "An order",
            "--key",
            "one",
            "--source",
            "shop.orders",
            "--fact",
            "initiative=blog",
        )
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out), {"id": "shop.orders:one"})
        folder = self.home / ".signals" / "bus" / "log"
        event = json.loads(next(folder.glob("*.jsonl")).read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(event["facts"], {"initiative": "shop"})

    def test_approve_target_and_refuse_classic_engine(self):
        lookup = self.home / "signals" / "lookups"
        lookup.mkdir(parents=True)
        (lookup / "books.py").touch()
        rc, out, err = self._main("approve", "--home", str(self.home), "lookup:books")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["rel_path"], "signals/lookups/books.py")
        self.toml.unlink()
        rc, _, err = self._main("tick", "--home", str(self.home), "--pretend-slept", "5m")
        self.assertEqual(rc, 1)
        self.assertIn('engine is "watch"', err)

    def test_tick_reports_snapshot_and_uses_owner_timezone(self):
        from dataclasses import replace

        (self.home / "owner.toml").write_text('timezone = "Europe/London"\n', encoding="utf-8")
        run_cli = bus_cli.service.run_cli

        def with_empty_root(args, ctx):
            self.assertEqual(ctx.tz.key, "Europe/London")
            return run_cli(args, replace(ctx, root=self.home / "root"))

        with patch.object(bus_cli.service, "run_cli", side_effect=with_empty_root):
            rc, out, err = self._main("tick", "--home", str(self.home), "--pretend-slept", "5m")
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out)["events"], 0)
        self.assertIn("sources", json.loads(self._main("--home", str(self.home), "status")[1]))

    def test_bad_facts_and_settings_fail_without_bus_state(self):
        rc, _, err = self._main(
            "--home", str(self.home), "emit", "--kind", "order", "--text", "An order", "--fact", "shop"
        )
        self.assertEqual(rc, 1)
        self.assertIn("--fact needs k=v", err)
        self.toml.write_text("signals = true\n", encoding="utf-8")
        rc, _, err = self._main("status", "--home", str(self.home))
        self.assertEqual(rc, 1)
        self.assertIn("[signals] must be a section", err)
        self.assertFalse((self.home / ".signals").exists())

    def test_bad_timezone_reports_error_without_reading_machine_timezone(self):
        (self.home / "owner.toml").write_text("timezone = 1\n", encoding="utf-8")
        rc, _, err = self._main("status", "--home", str(self.home))
        self.assertEqual(rc, 1)
        self.assertIn("timezone must name a time zone", err)
        (self.home / "owner.toml").unlink()
        with (
            patch.dict(os.environ, {"TZ": "shop"}),
            patch.object(Path, "read_text", side_effect=OSError),
            patch.object(Path, "open", side_effect=OSError),
        ):
            self.assertEqual(bus_cli._timezone(self.home).key, "UTC")

    def test_run_defers_sigterm_to_the_service_stop_flag(self):
        previous = signal.getsignal(signal.SIGTERM)

        def receives_sigterm(args, ctx, *, stop):
            self.assertEqual(args.command, "run")
            self.assertFalse(stop.is_set())
            signal.raise_signal(signal.SIGTERM)
            self.assertTrue(stop.is_set())
            return 0

        with patch.object(bus_cli.service, "run_cli", side_effect=receives_sigterm):
            self.assertEqual(self._main("run", "--home", str(self.home)), (0, "", ""))
        self.assertIs(signal.getsignal(signal.SIGTERM), previous)

    def test_cos_check_discovers_bus_problems(self):
        tree = self.home / "signals" / "tree.py"
        tree.parent.mkdir()
        tree.write_text("ROOT = 1\n", encoding="utf-8")
        out = io.StringIO()
        self.assertEqual(cos_cli.Cos(self.home, out=out).check(None), 1)
        self.assertIn("ROOT must be a node or a leaf", out.getvalue())

    def test_end_old_watch_does_not_signal_bus_process(self):
        import watch

        # Include signals.py in a harmless argument to exercise the earlier exemption.
        with watch.watch_lock(self.home / ".signals") as held:
            self.assertTrue(held)
            args = "/tmp/ann/core/bin/cos-bus.py run --home /tmp/signals.py\n"
            with (
                patch.object(cos_cli.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, args)),
                patch.object(cos_cli.os, "kill") as kill,
            ):
                cos_cli.Cos(self.home, out=io.StringIO()).end_old_watch(self.home, "Ann")
                kill.assert_not_called()
