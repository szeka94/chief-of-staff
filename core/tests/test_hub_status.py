"""The hub's status tool reports an initiative's parts and config problems."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from herdr import HerdrError
from test_cos_mcp import Base, cos_mcp


class HubStatusTests(Base):
    def setUp(self) -> None:
        super().setUp()
        env = patch.dict("os.environ", {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.config = self.shop / "initiative.toml"

    def test_clean_summary_and_part_details_use_cos_state(self) -> None:
        self.config.write_text(
            '[parts]\nweb = "true"\nworker = "true"\nservices = { run = "true", up = "true" }\n', encoding="utf-8"
        )
        session = self.hub(self.home, "t1")
        self.assertEqual(
            session.status().splitlines(),
            ["blog · 0/0 running · 1 problem(s) in initiative.toml", "shop · 2/3 running · ok · space: 3 tabs"],
        )
        self.assertEqual(
            session.status("shop").splitlines(),
            [
                "shop · 2/3 running · ok",
                "  web: running (command, tab web, idle)",
                "  worker: stopped (command, no tab worker)",
                "  services: running (command, its up check)",
                "  space shop · not on screen",
                "    tab im",
                "      t2 claude-code · initiative manager · idle",
                "    tab review",
                "      t3 claude-code · ticket run · idle",
                "    tab web",
                "      t4 shell ? · at prompt · part web",
            ],
        )

    def test_two_problems_are_content_but_check_stays_an_error(self) -> None:
        self.config.write_text(
            '[parts]\nweb = { run = "true", up = "true", bogus = 1, needs = ["worker"] }\nnotes = "true"\n',
            encoding="utf-8",
        )
        server = cos_mcp.Server(self.hub(self.home, "t1"), out=io.StringIO())
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call"}
        with (
            patch.object(cos_mcp.cos_cli.Cos, "state") as state,
            patch.object(self.herdr, "snapshot") as snapshot,
        ):
            reply = server.handle({**call, "params": {"name": "status", "arguments": {"initiative": "shop"}}})["result"]
            state.assert_not_called()
            snapshot.assert_not_called()
        check = server.handle({**call, "params": {"name": "check", "arguments": {"initiative": "shop"}}})["result"]
        self.assertFalse(reply["isError"])
        self.assertTrue(check["isError"])
        self.assertIn("shop · 0/2 running (2 unknown) · 2 problem(s)", reply["content"][0]["text"])
        self.assertIn("  web: unknown (command, not checked)", reply["content"][0]["text"])
        self.assertIn("  notes: unknown (command, not checked)", reply["content"][0]["text"])
        for problem in ("parts.web.bogus: unknown key", "parts.web.needs: no part 'worker'"):
            self.assertIn(f"  - {problem}", reply["content"][0]["text"])
            self.assertIn(f"  - {problem}", check["content"][0]["text"])

    def test_missing_file_is_content_and_scope_is_unchanged(self) -> None:
        self.config.unlink()
        self.assertEqual(self.hub(self.home, "t1").status(), "blog · 0/0 running · 1 problem(s) in initiative.toml")
        session = self.hub(self.shop, "t2")
        self.assertEqual(
            session.call("status", {}).splitlines(),
            ["shop · 0/0 running · 1 problem(s) in initiative.toml", f"  - no {self.config} (cos new shop makes one)"],
        )
        with self.assertRaisesRegex(cos_mcp.Refused, "own initiative only"):
            session.call("status", {"initiative": "blog"})

    def test_herdr_error_leaves_part_state_unknown(self) -> None:
        self.config.write_text('[parts]\nweb = "true"\n', encoding="utf-8")
        session = self.hub(self.home, "t1")
        with patch.object(self.herdr, "snapshot", side_effect=HerdrError("no window")):
            self.assertEqual(
                session.status("shop").splitlines(),
                [
                    "cos: Herdr: no window",
                    "shop · 0/1 running (1 unknown) · ok",
                    "  web: unknown (command, no Herdr to look in)",
                    "  space: unknown (Herdr: no window)",
                ],
            )

    def test_empty_portfolio_has_a_message(self) -> None:
        for config in (self.home / "initiatives").glob("*/initiative.toml"):
            config.unlink()
        self.assertEqual(
            self.hub(self.home, "t1").status(),
            f"cos: no initiative has an initiative.toml yet (in {self.home}/initiatives)",
        )
