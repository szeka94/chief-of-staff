"""The hub's `show` tool behind [chat] enabled, and the chat CLI's entry and `version`."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from argparse import ArgumentParser
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention
from chat.commands import _discovery
from test_cos_mcp import ROOT, Base, cos_mcp

CHAT = ROOT / "core" / "bin" / "chat.py"


def names(session: cos_mcp.Hub) -> list[str]:
    return [tool["name"] for tool in session.tools()]


class Show(Base):
    def turn_on(self, text: str = "[chat]\nenabled = true\n") -> None:
        with (self.home / "manager.toml").open("a", encoding="utf-8") as config:
            config.write(text)

    def test_absent_with_chat_off(self) -> None:
        sessions = [self.hub(self.home, "t1"), self.hub(self.shop, "t2"), self.hub(self.shop, "t3", agent=True)]
        for session in sessions:
            self.assertNotIn("show", names(session))
        with self.assertRaisesRegex(cos_mcp.Refused, "no tool 'show' here"):
            sessions[0].call("show", {"blocks": [{"type": "md", "text": "hi"}]})

    def test_a_bad_setting_leaves_it_off(self) -> None:
        self.turn_on('[chat]\nenabled = "yes"\n')
        self.assertNotIn("show", names(self.hub(self.home, "t1")))

    def test_every_role_has_it_after_attention_with_chat_on(self) -> None:
        self.turn_on()
        sessions = [
            self.hub(self.home, "t1"),
            self.hub(self.home, "t1", channel=False),
            self.hub(self.shop, "t2"),
            self.hub(self.shop, "t3", agent=True, opened_by="t2"),
            self.shell("t3"),
        ]
        for session in sessions:
            order = names(session)
            self.assertEqual(order[order.index("attention") + 1], "show")

    def test_it_checks_and_says_what_was_shown(self) -> None:
        self.turn_on()
        report = Path(self.tmp.name) / "report.md"
        report.write_text("# report\n", encoding="utf-8")
        blocks = [
            {"type": "md", "text": "Orders are **up**."},
            {"type": "chart", "kind": "bars", "title": "Orders", "data": [{"label": "Mon", "value": 3}]},
            {"type": "table", "columns": [{"key": "a", "label": "A"}], "rows": [{"a": "x"}, {"a": "y"}]},
            {"type": "file", "path": str(report)},
        ]
        said = self.hub(self.home, "t1").call("show", {"blocks": blocks})
        self.assertEqual(
            said, f"shown in the owner's chat: text, a bar chart (Orders), a table of 2 rows, the file {report}"
        )

    def test_a_bad_block_is_refused_by_name(self) -> None:
        self.turn_on()
        session = self.hub(self.shop, "t2")
        with self.assertRaisesRegex(cos_mcp.Refused, r"^block 1 \(chart\): kind must be bars or line"):
            session.call("show", {"blocks": [{"type": "chart", "kind": "pie", "title": "t", "data": []}]})
        gone = str(Path(self.tmp.name) / "gone.md")
        with self.assertRaisesRegex(cos_mcp.Refused, r"^block 1 \(file\): file .*gone.md doesn't exist"):
            session.call("show", {"blocks": [{"type": "file", "path": gone}]})

    def test_an_attention_block_is_one_the_caller_may_see(self) -> None:
        self.turn_on()
        queue = attention.queue_dir(self.home)
        fields = {"key": "pricing", "title": "Pricing", "kind": "decision", "about": "a", "decide": "b"}
        item, _ = attention.raise_item(queue, fields, {"role": "agent", "initiative": "shop", "raised_by": "t3"})
        block = {"blocks": [{"type": "attention", "id": item}]}
        self.assertEqual(self.hub(self.home, "t1").call("show", block), f"shown in the owner's chat: item {item}")
        self.assertIn(item, self.hub(self.shop, "t2").call("show", block))
        self.assertIn(item, self.hub(self.shop, "t3", agent=True, opened_by="t2").call("show", block))
        other = self.hub(self.shop, "t5", agent=True, opened_by="t2")  # another agent of shop
        with self.assertRaisesRegex(cos_mcp.Refused, r"^block 1 \(attention\): .*raised by t3, not you"):
            other.call("show", block)
        with self.assertRaisesRegex(cos_mcp.Refused, r"^block 1 \(attention\): no item shop.other"):
            self.hub(self.home, "t1").call("show", {"blocks": [{"type": "attention", "id": "shop.other"}]})


def clean_env(home: Path) -> dict[str, str]:
    keep = {
        k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "HERDR_", "HC_", "MANAGER_HOME", "COS_"))
    }
    return {**keep, "HOME": str(home)}


class Cli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)

    def chat(self, *argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(CHAT), "--home", str(self.home), *argv],
            capture_output=True,
            text=True,
            env=clean_env(self.home),
            check=False,
        )

    def test_version_says_whether_chat_is_on(self) -> None:
        off = self.chat("version", "--json")
        voice_off = {"enabled": False, "send": False}
        self.assertEqual(off.returncode, 0)
        self.assertEqual(json.loads(off.stdout), {"version": 1, "enabled": False, "voice": voice_off})
        (self.home / "manager.toml").write_text("[chat]\nenabled = true\n", encoding="utf-8")
        on = self.chat("version", "--json")
        self.assertEqual(on.stdout, '{"version": 1, "enabled": true, "voice": {"enabled": false, "send": false}}\n')
        self.assertEqual(self.chat("version").stdout, "chat protocol 1: on\n")

    def test_an_error_is_exit_1_and_plain_words(self) -> None:
        (self.home / "manager.toml").write_text('[chat]\nenabled = "yes"\n', encoding="utf-8")
        bad = self.chat("version", "--json")
        self.assertEqual(bad.returncode, 1)
        self.assertEqual(list(json.loads(bad.stdout)), ["error"])
        self.assertIn("[chat] enabled must be true or false", json.loads(bad.stdout)["error"])
        plain = self.chat("version")
        self.assertEqual((plain.returncode, plain.stdout), (1, ""))
        self.assertTrue(plain.stderr.startswith("chat: "), plain.stderr)

    def test_help_lists_the_commands_found(self) -> None:
        listed = self.chat("--help").stdout
        for path in sorted((ROOT / "core" / "lib" / "chat" / "commands").glob("[a-z]*.py")):
            name = re.search(r'^NAME = "([^"]+)"$', path.read_text(encoding="utf-8"), re.MULTILINE)
            self.assertIsNotNone(name, path)
            self.assertIn(name[1] if name else "", listed)  # its NAME (install_mod.py is install-mod)


class Discovery(unittest.TestCase):
    def test_a_command_is_one_file_in_the_folder(self) -> None:
        ap = ArgumentParser()
        sub = ap.add_subparsers(dest="command", required=True)
        loaded = []

        def load(name: str) -> ModuleType:
            loaded.append(name)
            module = ModuleType(name)
            module.NAME = name.rpartition(".")[2]
            module.HELP = "say hello to an initiative"
            module.arguments = lambda parser: parser.add_argument("initiative")
            module.run = lambda args, home: f"{args.initiative} in {home}"
            return module

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            for name in ("shop.py", "blog.py", "_helper.py", "acme.txt"):
                (path / name).touch()
            (path / "other.py").mkdir()
            _discovery.register(load, sub.add_parser, path)

        self.assertEqual(loaded, ["chat.commands.blog", "chat.commands.shop"])
        args = ap.parse_args(["shop", "acme"])
        self.assertEqual(args.chat_command(args, Path("/srv/home")), "acme in /srv/home")

    def test_the_entry_runs_what_discovery_bound(self) -> None:
        from importlib.util import module_from_spec, spec_from_file_location

        spec = spec_from_file_location("chat_cli", CHAT)
        assert spec is not None and spec.loader is not None
        cli = module_from_spec(spec)
        spec.loader.exec_module(cli)
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as home, redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(cli.main(["--home", home, "version", "--json"]), 0)
        voice_off = {"enabled": False, "send": False}
        self.assertEqual(json.loads(out.getvalue()), {"version": 1, "enabled": False, "voice": voice_off})


if __name__ == "__main__":
    unittest.main()
