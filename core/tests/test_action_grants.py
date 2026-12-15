"""Exact-action grant records, hook payloads, and one-use consumption."""

from __future__ import annotations

import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import action_grants as grants

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
WHO = grants.Raiser("t3", "shop-session", "agent", "shop")
COMMAND = "  echo 'Ann  shop'\n"
TOKEN = "panel-token-for-test"


class Grants(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.folder = grants.folder_for(self.home / "hub", self.home)

    def issue(self):
        item = {
            "id": "shop.ship",
            "action_revision": "a" * 32,
            "action": {"command": COMMAND},
            "grant_minutes": 30,
            **dict(zip(("raised_by", "session", "role", "initiative"), WHO)),
        }
        with grants.locked(self.folder):
            text = grants.issue(self.folder, item, TOKEN, NOW)
        self.assertIn(COMMAND, text)
        self.assertIn("00:30 UTC", text)
        return self.folder / "shop.ship.json"

    def use(self, who=WHO, command=COMMAND, token=TOKEN, now=NOW):
        return grants.consume(self.folder, who, command, token=token, now=now)

    def test_no_grant_or_no_exact_match(self):
        self.assertFalse(self.use())
        self.issue()
        for command in ("echo 'Ann shop'", COMMAND.strip(), COMMAND + "echo blog", "echo …"):
            self.assertFalse(self.use(command=command))
        for who in (WHO._replace(session="blog-session"), WHO._replace(terminal="t4"), WHO._replace(role="other")):
            self.assertFalse(self.use(who=who))
        self.assertFalse(self.use(token=""))
        self.assertFalse(self.use(token="other-token"))
        self.assertFalse(self.use(now=NOW + timedelta(minutes=30)))
        self.assertTrue(self.use(now=NOW + timedelta(minutes=29)))
        self.assertFalse(self.use())

    def test_initiative_manager_and_concurrent_use(self):
        self.issue()
        im = grants.Raiser("t2", "manager-session", "initiative-manager", "shop")
        self.assertFalse(self.use(who=im._replace(initiative="blog")))
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(self.use, [WHO, im, WHO, im]))
        self.assertEqual(sum(results), 1)
        self.assertEqual(len(list(self.folder.glob(".*.used"))), 1)

    def test_tamper_and_revoke(self):
        path = self.issue()
        signed = json.loads(path.read_text(encoding="utf-8"))
        signed["grant"]["command"] = "echo blog"
        path.write_text(json.dumps(signed), encoding="utf-8")
        self.assertFalse(self.use(command="echo blog"))
        self.assertFalse(self.use())
        prior = self.issue().read_bytes()
        with grants.locked(self.folder):
            grants.revoke(self.folder, "shop.ship")
        self.assertFalse(self.use())
        path.write_bytes(prior)
        self.assertFalse(self.use())

    def test_action_fields(self):
        fields = {"action": {"command": COMMAND}, "approves": "Yes"}
        self.assertEqual(grants.checked_action(fields, ["Yes"])["grant_minutes"], 30)
        self.assertEqual(
            grants.checked_action({**fields, "grant_minutes": 1440}, ["Yes"])["action"]["command"], COMMAND
        )
        self.assertEqual(grants.command_text("echo\u2028shop"), "")
        for change in (
            {"grant_minutes": 1441},
            {"grant_minutes": True},
            {"approves": "No"},
            {"action": {"command": "\0"}},
        ):
            with self.assertRaises(ValueError):
                grants.checked_action({**fields, **change}, ["Yes"])

    def test_native_hook_only(self):
        payload = {"hook_event_name": "PermissionRequest", "tool_name": "Bash"}
        self.assertEqual(grants.hook_command({**payload, "input_preview": json.dumps({"command": COMMAND})}), "")
        self.assertEqual(grants.hook_command({**payload, "tool_input": {"command": COMMAND}}), COMMAND)
        self.assertEqual(
            grants.hook_command({**payload, "tool_input": {"command": COMMAND, "dangerouslyDisableSandbox": True}}), ""
        )
        hooks = grants.hook_settings(self.home / "hub.py", self.home)["hooks"]
        self.assertEqual(hooks["PermissionRequest"][0]["matcher"], "Bash")
        self.assertIn("action-grants-hook", hooks["PermissionRequest"][0]["hooks"][0]["command"])

    def test_opt_in_and_answer_recording(self):
        self.assertFalse(grants.enabled(self.home))
        (self.home / "manager.toml").write_text("[attention]\naction_grants = true\n", encoding="utf-8")
        self.assertTrue(grants.enabled(self.home))
        item = {
            "id": "shop.ship",
            "action_revision": "b" * 32,
            "action": {"command": COMMAND},
            "grant_minutes": 30,
            **dict(zip(("raised_by", "session", "role", "initiative"), WHO)),
        }
        revision = grants.revision(item)
        self.assertEqual(grants.revision({}), "")
        self.assertNotEqual(revision, grants.revision({**item, "grant_minutes": 60}))
        checks = grants.AnswerChecks(lambda item: True, lambda: True)
        auth = grants.PanelAnswer(revision, TOKEN, True)
        with self.assertRaisesRegex(ValueError, "action changed"):
            grants.record_answer(
                self.folder,
                auth._replace(revision="stale"),
                load_item=lambda: item,
                save=lambda *, grant_result: grant_result,
                checks=checks,
                now=NOW,
            )

        def refuse(**fields):
            self.assertIn("Granted:", fields["grant_result"])
            raise OSError("unable to record the answer")

        with self.assertRaises(OSError):
            grants.record_answer(self.folder, auth, load_item=lambda: item, save=refuse, checks=checks, now=NOW)
        self.assertFalse(self.use())
        item["action_revision"] = "c" * 32
        auth = auth._replace(revision=grants.revision(item))
        text = grants.record_answer(
            self.folder, auth, load_item=lambda: item, save=lambda *, grant_result: "Recorded", checks=checks, now=NOW
        )
        self.assertIn("Recorded\n\nGranted:", text)
        self.assertTrue(self.use())
