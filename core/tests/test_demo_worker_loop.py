"""Run the seed's loop source against its disposable initiative and feed."""

from __future__ import annotations

import json
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from demo.model import derive_key
from demo.seed import SeedPaths, materialize

SOURCE = CORE / "demo/seed/home/initiatives/shop/sources/worker_loop.py"


class LoopSourceTests(unittest.TestCase):
    def test_probe_emits_transitions_and_checkpoints_each_poll(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder).resolve()
            materialize(SeedPaths(CORE.parent, directory), derive_key(directory))
            shop = directory / "home/initiatives/shop"
            poll = run_path(str(SOURCE))["poll"]
            request = {"config": {"home": str(shop)}, "now": 0, "bookmark": None}
            env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(directory / "os-home")}
            feed = directory / "feed/loop_state.json"
            for time, (status, expected) in enumerate(
                [
                    ("running", []),
                    ("waiting", ["loop_waiting"]),
                    ("waiting", []),
                    ("running", ["loop_back"]),
                    ("running", []),
                ]
            ):
                feed.write_text(json.dumps({"worker_loop": status}))
                result = poll({**request, "now": time}, env)
                self.assertEqual([row["kind"] for row in result[:-1]], expected)
                request.update(result[-1])

    def test_cli_speaks_the_probe_and_bus_protocols(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder).resolve()
            materialize(SeedPaths(CORE.parent, directory), derive_key(directory))
            feed = directory / "feed/loop_state.json"
            output = StringIO()
            with patch.object(sys, "argv", [str(SOURCE), str(feed), "worker_loop"]), redirect_stdout(output):
                run_path(str(SOURCE), run_name="__main__")
            self.assertEqual(output.getvalue(), "running\n")
            request = {
                "bookmark": None,
                "now": 1,
                "config": {"root": str(CORE.parent), "home": str(directory / "home/initiatives/shop")},
            }
            output = StringIO()
            with (
                patch.object(sys, "argv", [str(SOURCE)]),
                patch.object(sys, "path", sys.path.copy()),
                patch.object(sys, "stdin", StringIO(json.dumps(request))),
                patch.dict(
                    "os.environ",
                    {"HOME": str(directory / "os-home"), "PATH": "/usr/local/bin:/usr/bin:/bin"},
                    clear=True,
                ),
                redirect_stdout(output),
            ):
                run_path(str(SOURCE), run_name="__main__")
            self.assertEqual(json.loads(output.getvalue()), {"bookmark": {"issue": "", "starting_since": None}})
