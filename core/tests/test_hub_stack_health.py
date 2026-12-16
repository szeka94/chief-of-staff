"""The hub's status with health: each command part's own checks, and the tail of its tab."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import initiative as ini_lib
import stack_health
from hubtools.base import Refused
from test_cos_mcp import Base


def fake_run(results: dict[str, tuple[int | None, str]]):
    seen: list[str] = []

    def run(command: str, folder: Path, env: dict[str, str]) -> tuple[int | None, str]:
        seen.append(command)
        return results[command]

    return run, seen


class Report(Base):
    def probe(self, **kw: str) -> stack_health.Probe:
        return stack_health.Probe(kw.pop("name", "services"), Path("."), {}, **kw)

    def test_health_and_logs_with_error_count(self) -> None:
        run, seen = fake_run({"hc": (0, "booting\n5/5 up\n"), "lg": (0, "a\nERROR db timeout\nb\nc\n")})
        out = stack_health.report([self.probe(health="hc", logs="lg")], run, lambda t, n: "", lines=3)
        self.assertEqual(
            out,
            [
                "health:",
                '  services: healthy · "5/5 up"',
                "  services: logs, last 3 lines · 1 error line",
                "    | ERROR db timeout",
                "    | b",
                "    | c",
            ],
        )
        self.assertEqual(seen, ["hc", "lg"])

    def test_unhealthy_timeouts_and_failed_logs(self) -> None:
        run, _ = fake_run({"bad": (2, "db: connection refused\n"), "slow": (None, ""), "lg": (1, "no such stack\n")})
        out = stack_health.report(
            [self.probe(health="bad", logs="lg"), self.probe(name="q", health="slow")], run, lambda t, n: ""
        )
        self.assertIn('  services: UNHEALTHY (exit 2) · "db: connection refused"', out)
        self.assertIn("  q: UNHEALTHY (its health check timed out)", out)
        self.assertIn("  services: its logs command failed (exit 1)", out)

    def test_a_tab_part_shows_its_screen_and_a_bare_part_a_hint(self) -> None:
        run, _ = fake_run({})
        reads: list[tuple[str, int]] = []

        def read(terminal: str, lines: int) -> str:
            reads.append((terminal, lines))
            return "ready on :3000\n\n  Traceback (most recent call last)\n"

        out = stack_health.report(
            [self.probe(name="web", terminal="t9", tab="web"), self.probe(name="cron")], run, read, lines=500
        )
        self.assertEqual(reads, [("t9", stack_health.MAX_LINES)])
        self.assertIn("  web: tab web, last 200 lines · 1 error line", out)
        self.assertIn("    |   Traceback (most recent call last)", out)
        self.assertTrue(out[-1].startswith("  no health check or logs for: cron"))

    def test_an_unreadable_tab_is_said(self) -> None:
        def read(terminal: str, lines: int) -> str:
            raise RuntimeError("hc: gone")

        out = stack_health.report([self.probe(name="web", terminal="t9", tab="web")], fake_run({})[0], read)
        self.assertIn("  web: tab web can't be read: hc: gone", out)


class HubHealth(Base):
    def setUp(self) -> None:
        super().setUp()
        env = patch.dict("os.environ", {"HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        (self.shop / "initiative.toml").write_text(
            f'folder = "{self.folder}"\nlauncher = "sh -l"\n[parts]\nmanager = {{ tab = "im" }}\n'
            'web = "npm start"\n'
            'services = { run = "true", up = "true", health = "echo all up", '
            "logs = \"printf 'ok\\\\nfailed job 7\\\\n'\" }\n",
            encoding="utf-8",
        )

    def test_parts_keys_parse_and_validate(self) -> None:
        ini = ini_lib.load(self.home, "shop")
        self.assertEqual(ini.problems, [])
        self.assertEqual((ini.parts["services"].health, ini.parts["services"].logs[:6]), ("echo all up", "printf"))
        (self.shop / "initiative.toml").write_text(
            '[parts]\nagent = { launcher = "sh", health = "x" }\n', encoding="utf-8"
        )
        self.assertIn(
            "parts.agent.health: health is a command part's", " ".join(ini_lib.load(self.home, "shop").problems)
        )

    def test_status_with_health_for_the_initiative_manager(self) -> None:
        self.herdr.screens[self.term("shop", "web")["terminal"]] = "listening\nError: EADDRINUSE\n"
        out = self.hub(self.shop, "t2").call("status", {"health": True, "lines": 5})
        lines = out.splitlines()
        self.assertEqual(lines[0], "shop · 3/3 running · ok")
        tail = lines[lines.index("health:") :]
        self.assertEqual(
            tail,
            [
                "health:",
                '  services: healthy · "all up"',
                "  web: tab web, last 5 lines · 1 error line",
                "    | listening",
                "    | Error: EADDRINUSE",
                "  services: logs, last 5 lines · 1 error line",
                "    | ok",
                "    | failed job 7",
            ],
        )

    def test_without_health_nothing_runs(self) -> None:
        self.assertNotIn("health:", self.hub(self.shop, "t2").call("status", {}))

    def test_the_manager_names_one_initiative_and_an_initiative_manager_only_its_own(self) -> None:
        with self.assertRaisesRegex(Refused, "health is for one initiative"):
            self.hub(self.home, "t1").call("status", {"health": True})
        self.assertIn(
            "services: healthy", self.hub(self.home, "t1").call("status", {"initiative": "shop", "health": True})
        )
        with self.assertRaisesRegex(Refused, "its own initiative only"):
            self.hub(self.shop, "t2").call("status", {"initiative": "blog", "health": True})

    def test_a_broken_initiative_toml_is_not_probed(self) -> None:
        (self.shop / "initiative.toml").write_text('[parts]\nweb = { run = "x", nope = 1 }\n', encoding="utf-8")
        out = self.hub(self.shop, "t2").call("status", {"health": True})
        self.assertIn("health: not checked while initiative.toml has problems", out)
