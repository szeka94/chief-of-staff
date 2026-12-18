"""Check assembly flags and their opt-in translation without running either harness."""

from __future__ import annotations

import json
import os
import runpy
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

import harness
from launch_args import arguments
from skillstore.assembly import LaunchFiles, Session, assemble
from skillstore.launch import launch_args


class LaunchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.home, self.hub, self.cwd = (base / name for name in ("home", "hub", "shop"))
        self.root = base / "root"
        config = self.root / "core/skill-sets.toml"
        config.parent.mkdir(parents=True)
        config.write_text("agent = []\n", encoding="utf-8")
        self.adapter = base / "adapter.ts"
        self.adapter.touch()
        bin_dir = base / "bin"
        bin_dir.mkdir()
        (bin_dir / "python3").symlink_to(sys.executable)
        self.env = {
            "HOME": str(self.home),
            "COS_HUB_DIR": str(self.hub),
            "PATH": os.pathsep.join([str(bin_dir), os.defpath]),
            "HC_TERMINAL_ID": "shop-1",
            "COS_HARNESS_PROBE": "1",
        }
        for folder in (self.cwd, self.home):
            (folder / ".claude/skills").mkdir(parents=True)
        (self.home / ".claude/CLAUDE.md").write_text("Follow the shop brief.\n", encoding="utf-8")
        self.choice = harness.Choice("pi", "agent", "acme/review", str(self.adapter))

    def test_specialist_flags_only_name_the_files_the_harness_needs(self):
        session = Session(self.home, "specialist", "shop", "card", hide_user_settings=True)
        servers = {"shop": {"command": "shop-tools"}}
        with patch("skillstore.assembly.skills_for", return_value=[]):
            ready = assemble(session, self.root, "shop--review", self.hub, files=LaunchFiles(servers=servers))
        expected = [
            f"--add-dir={ready.folder}",
            f"--settings={ready.folder / 'settings.json'}",
            f"--mcp-config={ready.folder / 'mcp.json'}",
            "--strict-mcp-config",
            "--setting-sources=project,local",
        ]
        for name in ("claude", "pi"):
            self.assertEqual(launch_args(ready, name), expected)
        self.assertEqual(json.loads((ready.folder / "manifest.json").read_text())["flags"], expected)
        with self.assertRaisesRegex(ValueError, "unknown harness"):
            launch_args(ready, "shop")

    def test_pi_translates_assembled_agent_settings_and_servers_together(self):
        mission = self.home / "mission.md"
        mission.write_text("Read the shop brief.\n", encoding="utf-8")
        servers = {"shop": {"command": "shop-tools"}}
        files = LaunchFiles(mission=mission, settings={"env": {"COS_JOB": "draft"}}, servers=servers)
        session = Session(self.home, "specialist", "shop", "card", harness="pi")
        with patch("skillstore.assembly.skills_for", return_value=[]):
            ready = assemble(session, self.root, "shop--review", self.hub, files=files)
        flags = launch_args(ready, "pi")
        hub = {"cos": {"command": "cos-mcp"}}
        flags.append("--mcp-config=" + json.dumps({"mcpServers": hub}))
        options = {"model": self.choice.model, "adapter": str(self.adapter), "exact_skills": True}
        env = {**self.env, "COS_HARNESS": "pi", "COS_ROLE": "specialist", "COS_HARNESS_OPTIONS": json.dumps(options)}
        log = {"dropped": []}
        stand_in = runpy.run_path(str(CORE / "harness/pi/bin/claude"))
        cmd = stand_in["translate"]([*flags, "Read it."], env, self.cwd, self.home, self.hub, "shop-1", log)
        self.assertEqual(log["dropped"], ["--strict-mcp-config"])
        self.assertEqual(env["COS_JOB"], "draft")
        startup, prompt = _values(cmd, "--append-system-prompt")
        self.assertIn("feedback_guide", startup)
        self.assertIn("Read the shop brief.", Path(prompt).read_text())
        self.assertNotIn("name: card", Path(prompt).read_text())
        (mcp,) = _values(cmd, "--mcp-config")
        hub["cos"].update(lifecycle="keep-alive", directTools=True)
        self.assertEqual(json.loads(Path(mcp).read_text()), {"mcpServers": {**servers, **hub}})

    def test_shared_parser_accepts_new_flags_only_in_pi_mode(self):
        for switch in ("--strict-mcp-config", "--setting-sources=project,local"):
            with self.subTest(switch=switch), self.assertRaisesRegex(ValueError, "unknown argument"):
                list(arguments([switch]))
        self.assertEqual(
            list(arguments(["--setting-sources", "project,local", "Read it."], pi=True)),
            [("--setting-sources", ["project,local"]), ("", ["Read it."])],
        )
        for argv, reason in (
            (["--setting-sources", "--print"], "needs a value"),
            (["--strict-mcp-config=true"], "unknown argument"),
        ):
            with self.subTest(argv=argv), self.assertRaisesRegex(ValueError, reason):
                list(arguments(argv, pi=True))

    def probe(self, argv, *, exact=False, include_global=False):
        command = harness.wrap(
            ["claude", *argv], self.choice, "shop", exact_skills=exact, include_global_prompt=include_global
        )
        options = json.loads(command[1].split("=", 1)[1])
        self.assertEqual(options.get("exact_skills"), True if exact else None)
        result = subprocess.run(
            command, check=False, cwd=self.cwd, env=self.env, capture_output=True, text=True, timeout=10
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_pi_probe_keeps_only_explicit_skill_roots_when_exact(self):
        ready = assemble(Session(self.home, "agent", "shop", harness="pi"), self.root, "shop--review", self.hub)
        flags = launch_args(ready, "pi")
        log = self.probe([*flags, "--strict-mcp-config", "--setting-sources=project,local", "Read it."], exact=True)
        self.assertEqual(log["dropped"], ["--strict-mcp-config", "--setting-sources"])
        cmd = log["ran"]
        self.assertIn("--no-skills", cmd)
        self.assertEqual(_values(cmd, "--skill"), [str(ready.folder / ".claude/skills")])
        self.assertEqual(_values(cmd, "--append-system-prompt"), [])
        self.assertEqual(cmd[-1], "Read it.")
        self.assertFalse((self.hub / "harness/shop-1.global.md").exists())
        normal = self.probe(flags)["ran"]
        self.assertNotIn("--no-skills", normal)
        self.assertEqual(
            _values(normal, "--skill"), [str(p / ".claude/skills") for p in (ready.folder, self.cwd, self.home)]
        )
        self.assertEqual(len(_values(normal, "--append-system-prompt")), 1)
        opted_in = self.probe(flags, exact=True, include_global=True)["ran"]
        (prompt,) = _values(opted_in, "--append-system-prompt")
        self.assertEqual(Path(prompt).read_text(), "Follow the shop brief.\n")
        self.assertEqual(_values(opted_in, "--skill"), _values(cmd, "--skill"))


def _values(argv, flag):
    return [argv[index + 1] for index, arg in enumerate(argv) if arg == flag]
