"""Check lifecycle commands and authenticated clicks on the window driver."""

from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import action_grants
from demo.window import active_window
from demo.window_tour import _answer, _initiative_cue
from test_demo_window import Setup


class WindowLifecycleTests(Setup, unittest.TestCase):
    def setUp(self):
        self.setup()
        self.assertEqual(self.cli("up"), 0)

    def test_cli_commands_and_timeout_observations(self):
        commands = []

        def run(argv, env, folder, *, detach=False):
            if argv[:1] == ["python3"] and argv[2:3] == ["stop"]:
                commands.append((argv[2:], env["COS_HUB_DIR"]))
                if argv[-1] == "--now":
                    return CompletedProcess(argv, 0, "blog manager stopped", "")
                return CompletedProcess(argv, 1, "shop: wind-down timed out after 8 s; stopped nothing", "")
            return self.fake(argv, env, folder, detach=detach)

        window = active_window(self.resolved(), replace(self.deps, run_proc=run))
        (self.directory / "log").mkdir(exist_ok=True)
        _initiative_cue(window, ["stop", "shop"], simulated_outage=False)
        _initiative_cue(window, ["stop", "blog", "--now"], simulated_outage=False)
        _initiative_cue(window, ["run", "blog"], simulated_outage=False)
        self.assertEqual([argv for argv, _ in commands], [["stop", "shop"], ["stop", "blog", "--now"]])
        self.assertTrue(all(hub == str(self.resolved().place.hub_dir) for _, hub in commands))
        log = self.directory / "log/manager.jsonl"
        self.assertEqual([json.loads(line)["is_error"] for line in log.read_text().splitlines()], [True, False])
        _initiative_cue(window, ["stop", "shop"], simulated_outage=True)
        with self.assertRaisesRegex(ValueError, "outage not allowed"):
            _initiative_cue(window, ["stop", "blog"], simulated_outage=True)

    def test_auto_answer_posts_the_displayed_revision(self):
        item = {"id": "shop.pricing", "title": "Pricing action", "action_revision": "revision"}
        window = active_window(self.resolved(), self.deps)
        with patch("demo.window_tour._items", return_value=[item]):
            _answer(window, {"title_contains": "Pricing action", "choice": "Yes"}, auto=True)
        self.assertEqual(self.fake.calls[-2][0], ["herdr-app", "shot"])
        self.assertEqual(self.fake.calls[-1][0][-2:], ["--action-revision", action_grants.revision(item)])
