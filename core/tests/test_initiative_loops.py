"""Run the bundled source in-process with an explicit temp home and a fake stack."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(CORE / "lib"), str(CORE / "sources")]

from initiative_loops import InitiativeLoops

from watch import Watch, load_sources


class InitiativeLoopSource(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name)
        self.home = self.parent / "initiatives" / "shop"
        self.home.mkdir(parents=True)
        self.config = self.home / "initiative.toml"
        self.config.write_text(
            '[loops.shop]\nsocket = "shop.sock"\ngate = "shop-secrets"\nwaiting_after = 10\n', encoding="utf-8"
        )
        (self.home / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.parent}"\n', encoding="utf-8"
        )
        mock_env = patch.dict(os.environ, {"PATH": str(self.home), "HOME": str(self.home)}, clear=True)
        mock_env.start()
        self.addCleanup(mock_env.stop)
        self._fake_process_compose()

    def _fake_process_compose(self):
        script = self.home / "process-compose"
        script.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "from pathlib import Path\n"
            "from sys import argv\n"
            "assert argv[1:4] == ['--use-uds', '--unix-socket', str(Path.cwd() / 'shop.sock')]\n"
            "with Path('calls').open('a') as calls:\n"
            "    calls.write(argv[5] + '\\n')\n"
            "if argv[4:] == ['process', 'list', '--output', 'json']:\n"
            "    if not Path('processes.json').exists():\n"
            "        sys.exit('connection refused')\n"
            "    print(Path('processes.json').read_text())\n"
            "elif argv[4:] == ['process', 'logs', 'shop', '--tail', '1']:\n"
            "    print(Path('last-log').read_text())\n"
            "else:\n"
            "    sys.exit(2)\n",
            encoding="utf-8",
        )
        script.chmod(0o700)

    def _stack(self, status, gate="Completed", log="worked"):
        rows = [{"name": "shop", "status": status}, {"name": "shop-secrets", "status": gate}]
        (self.home / "processes.json").write_text(json.dumps(rows), encoding="utf-8")
        (self.home / "last-log").write_text(log, encoding="utf-8")

    def _names(self, home, *extra):
        return [s.name for s in load_sources(CORE / "sources", *extra, home=home)]

    def test_listing_only_for_explicit_initiative_home_with_valid_loops(self):
        baseline = self._names(None)
        self.assertNotIn("initiative_loops", baseline)
        self.assertEqual(self._names(self.parent), baseline)
        (self.parent / "initiative.toml").write_text(self.config.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(self._names(self.parent), baseline)
        self.assertEqual([name for name in self._names(self.home) if name not in baseline], ["initiative_loops"])
        local = self.home / "sources"
        local.mkdir()
        override = local / "initiative_loops.py"
        override.touch()
        self.assertEqual(self._names(self.home, local), baseline)
        for text in ("[loops]", '[loops.shop]\ncheck = ""', '[loops.shop]\ncheck = "printf running"\n[loops.blog]', ""):
            self.config.write_text(text, encoding="utf-8")
            self.assertEqual(self._names(self.home), baseline)
        override.write_text("from watch import Source\nclass Shop(Source):\n    pass\n", encoding="utf-8")
        self.assertIn("initiative_loops", self._names(self.home, local))

    def test_first_poll_off_then_only_changes_with_watch_memory(self):
        [source] = [s for s in load_sources(CORE / "sources", home=self.home) if s.name == "initiative_loops"]
        state = self.home / ".signals"
        watch = Watch([source], state, clock=lambda: 100, scope="shop")
        self._stack("Error", log="[stop] earlier\nfailed")
        [event] = watch.poll(force=True)
        self.assertEqual((event["kind"], event["tag"], event["level"]), ("loop_off", "shop", "important"))
        watch = Watch([source], state, clock=lambda: 200, scope="shop")
        self.assertEqual(watch.poll(force=True), [])
        self._stack("Running")
        [event] = watch.poll(force=True)
        self.assertEqual((event["kind"], event["level"]), ("loop_back", "info"))
        self.assertEqual(watch.poll(force=True), [])

    def test_waiting_and_intended_stops_are_distinct(self):
        source = InitiativeLoops()
        source.home = self.home
        memory = {}
        with patch("initiative_loops.time.time", side_effect=[100, 101, 102, 103, 113, 123, 133]):
            self.assertEqual(source.poll(memory), [])  # disconnected stack
            self._stack("Disabled")
            self.assertEqual(source.poll(memory), [])
            self.assertEqual((self.home / "calls").read_text(), "list\nlist\n")
            self._stack("Error", gate="Error", log="[stop] leaving")
            self.assertEqual(source.poll(memory), [])
            self._stack("Pending", gate="Error")
            self.assertEqual(source.poll(memory), [])
            [waiting] = source.poll(memory)
            self.assertEqual((waiting.kind, waiting.level), ("loop_waiting", "important"))
            self.assertEqual(source.poll(memory), [])
            self._stack("Running")
            [back] = source.poll(memory)
            self.assertEqual(back.kind, "loop_back")

    def test_custom_check_can_report_waiting_on_the_first_poll(self):
        script = self.home / "shop-check"
        script.write_text("#!/bin/sh\nprintf 'waiting\\n'\n", encoding="utf-8")
        script.chmod(0o700)
        self.config.write_text('[loops.shop]\ncheck = "./shop-check"\n', encoding="utf-8")
        source = InitiativeLoops()
        memory = {}
        self.assertEqual(source.poll(memory), [])
        source.home = self.home
        [signal] = source.poll(memory)
        self.assertEqual(signal.kind, "loop_waiting")
        self.assertEqual(source.poll(memory), [])
        self.assertFalse((self.home / "calls").exists())
