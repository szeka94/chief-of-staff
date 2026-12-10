"""Agent names at the terminal checks, without a real Herdr or manager."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import test_cos

ROOT = Path(__file__).resolve().parents[2]
harness = test_cos.cos.harness


class HarnessTest(test_cos.Base):
    def test_names(self) -> None:
        self.assertEqual(harness.AGENT_NAMES, {"claude": "claude-code", "pi": "pi"})
        for name in ("claude-code", "pi"):
            self.assertTrue(harness.is_agent(name))
        for name in ("claude", "zsh", "", None):
            self.assertFalse(harness.is_agent(name))

    def test_restart_wait_accepts_pi_only_for_an_initiative(self) -> None:
        self.manager_toml()
        self.write('launcher = "sh"\n[parts]\nmanager = {}\n')
        ini = self.load()
        snapshot = self.herdr.snapshot

        def pi_snapshot():
            snap = snapshot()
            for info in snap.live.values():
                info["agent"] = "pi"
            return snap

        self.herdr.snapshot = pi_snapshot
        self.assertEqual(self.cos.start_claude(ini, ini.parts["manager"], ["sh"]), (True, ""))
        manager, part, argv, _ = self.cos.restart_target(None, [])
        ok, why = self.cos.start_claude(manager, part, argv)
        self.assertFalse(ok)
        self.assertIn("pi, not Claude Code", why)

    def test_manager_lookup_and_fork_local(self) -> None:
        script = (ROOT / "bin" / "manager").read_text(encoding="utf-8")
        function = script.split("running_manager()", 1)[1].split("\n}", 1)[0]
        code = function.split("python3 -c '\n", 1)[1].split("' \"$HOME_DIR\"", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            terminals = [{"state": "live", "agent": "pi", "cwd": tmp, "address": "t1"},
                         {"state": "live", "agent": "claude-code", "cwd": tmp, "address": "t2"}]
            fork = Path(tmp)
            lib = fork / "core" / "lib"
            lib.mkdir(parents=True)
            (lib / "harness.py").write_bytes((ROOT / "core" / "lib" / "harness.py").read_bytes())
            (fork / "typing.py").write_text('ITEM = "shop"\n', encoding="utf-8")
            (fork / "__future__.py").write_text('ITEM = "shop"\n', encoding="utf-8")
            (fork / "cos-hub").mkdir()
            env = {"HOME": tmp, "XDG_RUNTIME_DIR": tmp}
            def lookup(items):
                result = subprocess.run([sys.executable, "-c", code, tmp], input=json.dumps({"terminals": items}),
                                        capture_output=True, text=True, env=env, cwd=tmp)
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout.strip()
            self.assertEqual(lookup(terminals), "t2")
            self.assertEqual(lookup(terminals[:1]), "")
        pattern = re.search(r"^FORK_LOCAL='(.*)'$", script, re.MULTILINE).group(1)
        for path in ("mission.md", "state.md", "journal.md", "TODO.md", "IDEAS.md", "manager.toml",
                     ".claude/settings.json", *(f"{name}/file" for name in
                     ("initiatives", "reports", "archive", "briefings", "sources", "dispatchers", "asks",
                      "attention", "inbox", "overrides", ".signals", "policies"))):
            self.assertRegex(path, pattern)
        for path in ("core/file", "policies-other/file", ".signals-other/file"):
            self.assertNotRegex(path, pattern)
