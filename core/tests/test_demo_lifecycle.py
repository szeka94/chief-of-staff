"""Exercise lifecycle adapters without any real shell or window."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import action_grants
import attention
from demo.lifecycle import answer_action, initiative_args, native_gate, stop_result
from place import Place


class LifecycleTests(unittest.TestCase):
    def test_command_boundary(self):
        self.assertEqual(initiative_args(["run", "blog"]), ("run", "blog", False))
        self.assertEqual(initiative_args(["stop", "shop", "--now"]), ("stop", "shop", True))
        for args in ([], ["update", "shop"], ["run", "acme"], ["stop", "shop", "--force"]):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "not allowed"):
                initiative_args(args)
        self.assertTrue(stop_result(1, "wind-down timed out").is_error)
        self.assertFalse(stop_result(0, "shop stopped").is_error)
        with self.assertRaisesRegex(ValueError, "could not stop"):
            stop_result(1, "could not stop")

    def test_native_hook_only_uses_its_authoritative_reply(self):
        tool_input = {"command": "printf shop"}
        hook = Mock(side_effect=[{}, action_grants.allow_reply()])
        self.assertEqual(native_gate("shop-session", tool_input, hook)["decision"], "ask")
        self.assertEqual(native_gate("shop-session", tool_input, hook)["decision"], "allow")
        hook.assert_called_with(
            {
                "hook_event_name": "PermissionRequest",
                "tool_name": "Bash",
                "session_id": "shop-session",
                "tool_input": tool_input,
            }
        )

    def test_answer_checks_displayed_revision_and_panel_token(self):
        with TemporaryDirectory() as directory:
            home = Path(directory)
            window = home / "window"
            window.mkdir()
            at = Place(home, "shop", "cos-shop", window, home / "hub", "@shop")
            (home / "manager.toml").write_text("[attention]\naction_grants = true\n")
            token = attention.read_token(attention.make_token(window / attention.TOKEN))
            now = datetime.fromtimestamp(0, timezone.utc)
            save = Mock(return_value="answered")
            payload = {"choice": "Yes"}
            answer_action(at, {}, save, token=token, now=now, payload=payload)
            save.assert_called_once_with(grant_result="")
            queue = attention.queue_dir(home)
            folder = action_grants.folder_for(at.hub_dir, home)
            action = {"action": {"command": "printf shop"}, "approves": "Yes", "grant_minutes": 1}
            fields = {
                "key": "shop",
                "title": "Shop check",
                "kind": "approve",
                "about": "Pricing",
                "decide": "Run?",
                "options": ["Yes", "No"],
            }
            who = {"role": "manager", "raised_by": "t1", "session": "shop-session", "initiative": ""}
            identity, _ = attention.raise_item(queue, fields, who, grant_folder=folder, action_fields=action)
            item, _ = attention.load(queue, identity)
            with self.assertRaisesRegex(ValueError, "action changed"):
                answer_action(at, {**item, "approves": "No"}, save, token=token, now=now, payload=payload)
            answer_action(at, item, save, token="other", now=now, payload=payload)
            save.assert_called_with(grant_result=action_grants.NO_GRANT)
            answer_action(at, item, save, token=token, now=now, payload=payload)
            self.assertIn("Granted", save.call_args.kwargs["grant_result"])
