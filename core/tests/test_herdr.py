"""Herdr calls set the target's environment, not the caller's."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import herdr
import place


class HerdrPlace(unittest.TestCase):
    def test_herdr_calls_for_a_keyed_home_do_not_inherit_markers(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            home = root / "shop"
            home.mkdir()
            (home / "manager.toml").write_text('[machine]\nkey = "shop"\n', encoding="utf-8")
            ambient = {
                "HOME": folder,
                "HC_SESSION": "cos-blog",
                "HERDR_APP_HOME": str(root / "blog"),
                "HC_TERMINAL_ID": "t1",
                "HC_SOCKET": str(root / "socket"),
                "HERDR_SETTING": "blog",
                "COS_HUB_DIR": str(root / "cos-hub-blog"),
                "XDG_RUNTIME_DIR": str(root / "run"),
            }
            shop = place.load(home, env=ambient, user_home=root)
            with patch.dict("os.environ", ambient, clear=True), patch.object(herdr.subprocess, "run") as run:
                run.return_value = CompletedProcess([], 0, stdout="{}")
                herdr.Herdr(shop).snapshot()
            self.assertEqual(
                [call.args[0] for call in run.call_args_list], [["herdr-app", "ls"], ["hc", "ls", "--json"]]
            )
            for call in run.call_args_list:
                env = call.kwargs["env"]
                self.assertEqual({key: env[key] for key in shop.env()}, shop.env())
                self.assertEqual(env["MANAGER_HOME"], str(home))
                self.assertTrue({"HC_SOCKET", "HC_TERMINAL_ID", "HERDR_SETTING"}.isdisjoint(env))

    def test_primary_keeps_the_ambient_herdr_values(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            ambient = {"HOME": folder, "HC_SESSION": "acme", "HERDR_APP_HOME": str(root / "herdr")}
            with patch.dict("os.environ", ambient, clear=True):
                self.assertEqual(herdr.clean_env(at=place.current(root)), herdr.clean_env())


class Busy(unittest.TestCase):
    def test_what_a_shell_runs_in_front_of_itself(self):
        cases = {
            "at its prompt": ({"pid": 7, "foreground": {"pid": 7, "name": "zsh"}}, ""),
            "a dev server": ({"pid": 7, "foreground": {"pid": 9, "name": "npm", "argv": ["npm", "run"]}}, "npm"),
            "no name": ({"pid": 7, "foreground": {"pid": 9, "argv": ["make"]}}, "make"),
            "hc doesn't say": ({"pid": 7}, "unknown"),
        }
        for what, (got, wanted) in cases.items():
            with self.subTest(what), patch.object(herdr.Herdr, "_call", return_value=got) as call:
                self.assertEqual(herdr.Herdr().busy("t1"), wanted)
                call.assert_called_once_with("hc", "get", "t1", "--json")


class AgentDelivery(unittest.TestCase):
    def test_shell_or_stale_labels_never_receive_an_agent_message(self):
        ui = herdr.Herdr()
        for status in (None, {}, {"app": "zsh", "state": "idle"}, {"app": "codex", "state": "blocked"}):
            terminal = {"state": "live", "labels": {"cos": "1"}, "status": status}
            with patch.object(ui, "_call", return_value=terminal) as call:
                with self.assertRaises(herdr.HerdrError):
                    ui.send("t1", "hello")
                call.assert_called_once_with("hc", "get", "t1", "--json")

    def test_nothing_typed_is_a_key(self):
        ui = herdr.Herdr()
        idle = {"state": "live", "status": {"app": "claude-code", "state": "idle"}}
        text, clean = "a\x1b[20\x1b[201~1~\x15!id\r\x03b\r\n\tc \x9b\x7f\u2192 é", "a[20[201~1~!id\nb\n\tc \u2192 é"
        with patch.object(ui, "get", return_value=idle), patch.object(ui, "_call") as call:
            ui.send("t1", text)
            self.assertEqual(call.call_args.args[3], clean)
            ui.do("tab.new", {"name": "docs", "task": text})
            self.assertEqual(json.loads(call.call_args.args[3]), {"name": "docs", "task": clean})

    def test_guard_the_delivery_against_program_exit(self):
        ui = herdr.Herdr()
        for app, state in (("pi","idle"), ("claude-code","working"), ("codex","done")):
            result = {"state":"live", "status":{"app":app, "state":state}}
            with patch.object(ui, "get", return_value=result), patch.object(ui, "_call") as call:
                ui.send("t1", "hello", timeout=75)
                guard = [] if state == "done" else ["--if", state]
                call.assert_called_once_with("hc", "send", "t1", "hello", *guard, "--json", timeout=75)
