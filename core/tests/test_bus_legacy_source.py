"""The shipped sources poll unchanged in both home layouts."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import instance
from bus.legacy_source import run_file
from bus.proc import build_env, run
from bus.source_spec import load_all
from watch import Signal, load_sources


class LegacySourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.shop = self.home / "initiatives/shop"
        self.shop.mkdir(parents=True)
        (self.home / "manager.toml").write_text("", encoding="utf-8")
        (self.shop / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home}"\n', encoding="utf-8"
        )
        tools = self.home / "tools"
        tools.mkdir()
        hc = tools / "hc"
        hc.write_text("#!/bin/sh\nprintf '%s\\n' '{\"terminals\":[]}'\n", encoding="utf-8")
        hc.chmod(0o700)
        git = tools / "git"
        git.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        git.chmod(0o700)
        for name in ("herdr", "hub", "xdg"):
            (self.home / name).mkdir()
        self.env = build_env(
            {
                **os.environ,
                "PATH": str(tools),
                "HOME": str(self.home),
                "TZ": "UTC",
                "HC_SESSION": "cos-shop",
                "HERDR_APP_HOME": str(self.home / "herdr"),
                "HERDR_HOME": str(self.home / "herdr"),
                "COS_HUB_DIR": str(self.home / "hub"),
                "XDG_RUNTIME_DIR": str(self.home / "xdg"),
            },
            (),
        )
        for box, kind in (("inbox", "task"), ("outbox", "report")):
            entry = instance.write_entry(self.shop / box, kind, "shop", "Review the shop", "Check the status.")
            os.utime(entry, (entry.stat().st_mtime - 30,) * 2)

    def test_every_shipped_source_matches_direct_poll(self):
        files = sorted((CORE / "sources").glob("*.py"))
        self.assertEqual(len(files), 17)
        (self.shop / "initiative.toml").write_text(
            '[loops.shop]\ncheck = "/bin/sh -c \'echo running\'"\n', encoding="utf-8"
        )
        specs = {item.name: item for item in load_all(self.home, CORE.parent, self.home / ".signals/bus")}
        self.assertNotIn("initiative_loops", specs)
        self.assertNotIn("shop.initiative_loops", specs)
        self.assertIn("initiative_loops", {item.name for item in load_sources(CORE / "sources", home=self.shop)})
        for home, prefix in ((self.home, ""), (self.shop, "shop.")):
            self.check_home(files, home, prefix, specs)

    def test_specialist_health_is_excluded_only_when_bundled(self):
        bus_dir = self.home / ".signals/bus"
        names = {item.name for item in load_all(self.home, CORE.parent, bus_dir)}
        self.assertNotIn("specialist_health", names)
        self.assertNotIn("shop.specialist_health", names)
        programs = {}
        for home, prefix in ((self.home, ""), (self.shop, "shop.")):
            program = home / "sources" / "specialist_health.py"
            program.parent.mkdir()
            program.write_text("from watch import Source\nclass Local(Source):\n    pass\n", encoding="utf-8")
            programs[prefix + program.stem] = program
        specs = {item.name: item for item in load_all(self.home, CORE.parent, bus_dir)}
        for name, program in programs.items():
            self.assertEqual(specs[name].program, program)

    def test_installed_source_with_same_name_is_still_discovered(self):
        sources = self.shop / "sources"
        sources.mkdir()
        program = sources / "initiative_loops.py"
        program.write_text("from watch import Source\nclass Shop(Source):\n    pass\n", encoding="utf-8")
        specs = {item.name: item for item in load_all(self.home, CORE.parent, self.home / ".signals/bus")}
        self.assertEqual(specs["shop.initiative_loops"].program, program)

    def check_home(self, files, home, prefix, specs):
        with patch.dict(os.environ, self.env, clear=True):
            direct = {item.name: item for item in load_sources(CORE / "sources", home=home)}
            for file in files:
                with self.subTest(file=file.stem, scope=prefix):
                    self.check_source(file, home, prefix, specs, direct)

    def check_source(self, file, home, prefix, specs, direct):
        memory = {"had": []} if file.stem == "news" else {}
        payload = {"bookmark": dict(memory), "config": {"home": str(home)}, "now": 100}
        source = direct.get(file.stem)
        raw = source.poll(memory) if source else []
        expected = [{k: getattr(signal, k) for k in Signal.__slots__} for signal in raw or []]
        spec = specs.get(prefix + file.stem)
        # Use the same adapter command for files intentionally excluded from discovery.
        argv = spec.argv if spec else (*specs["shop.initiative_inbox"].argv[:-2], str(file), str(home))
        self.assertEqual(run_file(file, home, {**payload, "bookmark": dict(payload["bookmark"])}), (expected, memory))
        result = run(argv, payload, env=self.env, timeout=5, cwd=home)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([json.loads(line) for line in result.stdout.splitlines()], [*expected, {"bookmark": memory}])

    def test_stdout_is_reserved_for_wire_lines(self):
        file = self.home / "orders.py"
        file.write_text(
            'from watch import Source\nprint("loading")\nclass Orders(Source):\n'
            '    def poll(self, memory):\n        print("polling")\n',
            encoding="utf-8",
        )
        with patch("sys.stderr") as stderr:
            self.assertEqual(run_file(file, self.home, {}), ([], {}))
        self.assertIn("loading", [args[0][0] for args in stderr.write.call_args_list])
        self.assertIn("polling", [args[0][0] for args in stderr.write.call_args_list])
        with self.assertRaises(ValueError):
            run_file(file, self.home, {"bookmark": []})
