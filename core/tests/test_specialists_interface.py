"""Inspect interfaces and run class checks without a manager or a live session."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from specialists import interface, store
from specialists.manifest import Interface, McpSlot, SpecialistClass


class InterfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.shop = store.HomeRef.parse("shop")
        self.folder = store.interface_dir(self.home, self.shop, "card")
        self.config = self.folder / "interface.toml"
        self.klass = SpecialistClass(
            "card",
            1,
            "Make a card",
            "session",
            (),
            Interface(("brand/logo",), ("docs/voice",), "python3 check.py", 3),
            "sha",
        )
        self.logo = self.folder / "brand" / "logo"
        self.logo.parent.mkdir(parents=True)
        self.logo.write_text("Ann", encoding="utf-8")

    def test_required_optional_and_hash_of_the_whole_tree(self) -> None:
        start = interface.load(self.home, self.shop, self.klass)
        self.assertEqual(start.problems, ())
        self.assertEqual(start.missing_optional, ("docs/voice",))
        self.assertEqual(start, interface.load(self.home, self.shop, self.klass))
        voice = self.folder / "docs" / "voice"
        voice.parent.mkdir()
        voice.write_text("Plain words", encoding="utf-8")
        added = interface.load(self.home, self.shop, self.klass)
        self.assertNotEqual(added.interface_sha, start.interface_sha)
        self.assertEqual(added.missing_optional, ())
        self.logo.unlink()
        missing = interface.load(self.home, self.shop, self.klass)
        self.assertEqual(missing.problems, ("brand/logo missing",))
        self.assertNotEqual(missing.interface_sha, added.interface_sha)

    def test_absent_root_is_empty_and_refuses_links_and_config_errors(self) -> None:
        self.assertEqual(interface.sample(self.home, self.klass).problems, ("brand/logo missing",))
        bad = self.folder / "docs"
        bad.symlink_to(self.logo)
        self.assertIn("must not contain links", interface.load(self.home, self.shop, self.klass).problems[0])
        bad.unlink()
        for content, reason in (
            ("[narrow", "interface.toml: line"),
            ('[extra]\nname = "Ann"', "unknown field extra"),
            ('[narrow]\nallow = ["Read"]', "unknown field allow"),
            ('[narrow]\nask = "Read"', "expected a list"),
            ('mcp = "notes"', "expected a table"),
            ('[mcp]\nnotes = "shop-notes"', "unknown MCP slot"),
        ):
            with self.subTest(content=content):
                self.config.write_text(content, encoding="utf-8")
                self.assertIn(reason, interface.load(self.home, self.shop, self.klass).problems[0])

    def test_bindings_to_toml_dot_mcp_and_owner_servers(self) -> None:
        klass = replace(self.klass, mcp=(("notes", McpSlot(True, "read", ("list",))),))
        self.assertIn("needs a binding", interface.load(self.home, self.shop, klass).problems[0])
        bindings = '[mcp]\nnotes = "shop-notes"\n[narrow]\nonly = ["Read"]'
        self.config.write_text(bindings, encoding="utf-8")
        self.assertIn("unknown server", interface.load(self.home, self.shop, klass).problems[0])
        initiative = self.home / "initiatives" / "shop" / "initiative.toml"
        initiative.write_text('[mcp.shop-notes]\ncommand = "notes"', encoding="utf-8")
        loaded = interface.load(self.home, self.shop, klass)
        self.assertEqual(loaded.problems, ())
        self.assertEqual(loaded.bindings, (("notes", "shop-notes"),))
        self.assertEqual(loaded.narrow, (("only", ("Read",)),))
        initiative.write_text('folder = "~/shop"', encoding="utf-8")
        self.assertIn("user's home", interface.load(self.home, self.shop, klass).problems[0])
        workspace = self.home / "shop"
        workspace.mkdir()
        (workspace / ".mcp.json").write_text(json.dumps({"mcpServers": {"shop-notes": {"command": "notes"}}}))
        self.assertFalse(interface.load(self.home, self.shop, klass, user_home=self.home).problems)
        owner_folder = store.interface_dir(self.home, store.HomeRef.owner(), "card")
        owner_folder.parent.mkdir(parents=True)
        self.folder.rename(owner_folder)
        (self.home / "manager.toml").write_text('[mcp.shop-notes]\ncommand = "notes"', encoding="utf-8")
        self.assertFalse(interface.load(self.home, store.HomeRef.owner(), klass).problems)

    def test_check_has_clean_env_and_never_runs_missing_parts(self) -> None:
        runner = Mock(return_value=interface.CheckResult(False, "\n".join(map(str, range(25)))))
        cwd = store.class_dir(self.home, "card")
        snapshot = interface.load(self.home, self.shop, self.klass)
        result = interface.check(cwd, self.klass, snapshot, self.shop, runner=runner)
        runner.assert_called_once_with(
            interface.Invocation(
                ("python3", "check.py"),
                cwd,
                {
                    "PATH": os.defpath,
                    "COS_INTERFACE": str(self.folder),
                    "COS_SPECIALIST": "card",
                    "COS_SPECIALIST_HOME": "shop",
                },
                3,
            )
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.output.splitlines(), list(map(str, range(5, 25))))
        self.logo.unlink()
        snapshot = interface.load(self.home, self.shop, self.klass)
        result = interface.check(cwd, self.klass, snapshot, self.shop, runner=runner)
        self.assertEqual(result, (False, "brand/logo missing"))
        self.assertEqual(runner.call_count, 1)

    def test_executable_is_selected_from_the_class_folder(self) -> None:
        klass = replace(self.klass, interface=replace(self.klass.interface, check='check "one word"'))
        cwd = store.class_dir(self.home, "card")
        runner = Mock(return_value=interface.CheckResult(True, "card made"))
        self.assertTrue(
            interface.check(cwd, klass, interface.load(self.home, self.shop, klass), self.shop, runner=runner).ok
        )
        self.assertEqual(runner.call_args.args[0].argv, ("./check", "one word"))

    def test_process_output_failure_and_timeout(self) -> None:
        argv = (sys.executable, "-c", "import sys; sys.stderr.write('no card'); sys.exit(3)")
        invocation = interface.Invocation(argv, self.home, {}, 3)
        self.assertEqual(interface.run_process(invocation), (False, "no card"))
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired(argv, 3, output=b"started")):
            result = interface.run_process(invocation)
        self.assertFalse(result.ok)
        self.assertIn("started\nCheck timed out", result.output)
        self.assertIn("Could not run", interface.run_process(replace(invocation, cwd=self.home / "blog")).output)
