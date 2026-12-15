"""Test readiness and detached stops through the real tool catalog."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import winddown
from hubtools.base import Refused
from hubtools.winddown import ready_to_stop
from test_cos_mcp import Base


class WindDownTools(Base):
    def setUp(self):
        super().setUp()
        self.config = self.home / "manager.toml"
        self.manager = self.hub(self.home, "t1")
        self.im = self.hub(self.shop, "t2")
        self.worker = self.hub(self.shop, "t3", agent=True)

    def enable(self):
        self.config.write_text('[cos]\nstop = "wind-down"\n', encoding="utf-8")

    def test_acknowledge_only_the_live_request_and_terminal(self):
        with self.assertRaisesRegex(Refused, "no tool"):
            self.im.call("ready_to_stop", {"note": "Waiting"})
        self.enable()
        with self.assertRaisesRegex(Refused, "no active"):
            self.im.call("ready_to_stop", {"note": "Waiting"})
        with winddown._request(self.spool.root / "winddown" / "shop", "t2", 10) as request:
            for wrong in [self.worker, self.manager]:
                with self.assertRaisesRegex(Refused, "only the initiative manager"):
                    ready_to_stop(wrong, "Wrong caller")
            with self.assertRaisesRegex(Refused, "no active"):
                self.hub(self.shop, "t3").call("ready_to_stop", {"note": "Wrong terminal"})
            with self.assertRaisesRegex(Refused, "short note"):
                self.im.call("ready_to_stop", {"note": " "})
            self.assertIn("End your turn", self.im.call("ready_to_stop", {"note": "Pick up the review"}))
            ready = json.loads((request / "ready").read_text(encoding="utf-8"))
            self.assertEqual(
                ready, {"initiative": "shop", "note": "Pick up the review", "terminal": "t2", "time": self.t[0]}
            )

    def test_manager_stop_is_detached_only_when_enabled(self):
        spawned = []
        self.manager.spawn = lambda *args: spawned.append(args)
        self.enable()
        with self.assertRaisesRegex(Refused, "positive integer"):
            self.manager.call("stop", {"initiative": "shop", "words": ["manager"], "timeout": 0})
        with self.assertRaisesRegex(Refused, "not an initiative name"):
            self.manager.call("stop", {"initiative": ""})
        with self.assertRaisesRegex(Refused, "no .*initiative.toml"):
            self.manager.call("stop", {"initiative": "acme"})
        with self.assertRaisesRegex(Refused, "needs the portfolio manager"):
            self.hub(self.home, "").call("stop", {"initiative": "shop"})
        self.assertIn(
            "will send the result",
            self.manager.call(
                "stop",
                {
                    "initiative": "shop",
                    "words": ["manager"],
                    "now": True,
                    "force": True,
                    "timeout": 3,
                },
            ),
        )
        ((cmd, env, log),) = spawned
        self.assertEqual(
            cmd[2:], ["stop", "shop", "manager", "--report-to", "t1", "--force", "--now", "--timeout", "3"]
        )
        self.assertEqual(env["MANAGER_HOME"], str(self.home))
        self.assertEqual(env["COS_HUB_DIR"], str(self.spool.root))
        self.assertEqual(env["HC_SESSION"], self.manager.place.hc_session)
        self.assertEqual(log.parent, self.spool.root / "winddown")
        self.assertFalse(self.herdr.calls)
        self.config.unlink()
        self.assertIn("stopped", self.manager.call("stop", {"initiative": "shop", "words": ["manager"]}))
        self.assertEqual(len(spawned), 1)

    def test_initiative_manager_stays_immediate_for_other_parts(self):
        self.enable()
        with self.assertRaisesRegex(Refused, "doesn't stop itself"):
            self.im.call("stop", {"initiative": "shop", "words": ["manager"]})
        self.assertIn("stopped", self.im.call("stop", {"initiative": "shop", "words": ["web"]}))
        self.assertEqual(self.herdr.tabs("shop"), ["im", "review"])
