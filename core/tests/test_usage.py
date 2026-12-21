"""The usage tool: the index over agents' logs, who each session was, prices and the report."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from dataclasses import asdict

from hubtools import Refused, usage_tool
from specialists import background
from usage import ledger, places, prices, report, scan, service, text

NOW = datetime(2026, 3, 10, 15, 30, tzinfo=timezone.utc).timestamp()
SHOP_SID = "11111111-1111-4111-8111-111111111111"
IM_SID = "22222222-2222-4222-8222-222222222222"
TICKET_SID = "33333333-3333-4333-8333-333333333333"
LOST_SID = "44444444-4444-4444-8444-444444444444"
MGR_SID = "55555555-5555-4555-8555-555555555555"


def stamp(seconds_before: float) -> str:
    return datetime.fromtimestamp(NOW - seconds_before, timezone.utc).isoformat().replace("+00:00", "Z")


def assistant(
    mid: str,
    before: float,
    model: str = "claude-opus-5-5",
    *,
    inp: int = 10,
    out: int = 100,
    w5: int = 0,
    w1: int = 1000,
    read: int = 5000,
    cwd: str = "",
    sid: str = "",
    **usage: object,
) -> dict:
    return {
        "type": "assistant",
        "timestamp": stamp(before),
        "cwd": cwd,
        "sessionId": sid,
        "message": {
            "id": mid,
            "model": model,
            "content": [{"type": "text", "text": "secret words"}],
            "usage": {
                "input_tokens": inp,
                "output_tokens": out,
                "cache_read_input_tokens": read,
                "cache_creation_input_tokens": w5 + w1,
                "cache_creation": {"ephemeral_5m_input_tokens": w5, "ephemeral_1h_input_tokens": w1},
                **usage,
            },
        },
    }


def lines(*records: dict) -> str:
    return "".join(json.dumps(r) + "\n" for r in records)


class Fixture(unittest.TestCase):
    """A made-up portfolio: the manager, shop (an initiative manager, a repo, ticket worktrees), blog."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        (self.home / "initiatives" / "shop").mkdir(parents=True)
        (self.home / "initiatives" / "blog").mkdir(parents=True)
        (self.home / "manager.toml").write_text("", encoding="utf-8")
        self.shop_repo = self.root / "src" / "shop"
        (self.shop_repo / ".worktrees" / "shop-12").mkdir(parents=True)
        (self.home / "initiatives" / "shop" / "initiative.toml").write_text(
            f'folder = "{self.shop_repo}"\n', encoding="utf-8"
        )
        (self.home / "initiatives" / "blog" / "initiative.toml").write_text("", encoding="utf-8")
        (self.home / "initiatives" / "shop" / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home}"\n', encoding="utf-8"
        )
        self.index = self.root / "index"
        self.xdg = self.root / "state"
        self.env = {
            "HOME": str(self.root),
            "XDG_STATE_HOME": str(self.xdg),
            "COS_TRACE_DIR": str(self.root / "trace"),
            "CLAUDE_CONFIG_DIR": str(self.root / "claude"),
            "PI_CODING_AGENT_DIR": str(self.root / "pi"),
            "CODEX_HOME": str(self.root / "codex"),
            "COS_USAGE_DIR": str(self.index),
        }
        self.roots = scan.Roots.from_env(self.env)
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)

    def transcript(self, folder: str, sid: str, text: str, sub: str = "") -> Path:
        base = self.roots.claude / folder
        path = base / sid / "subagents" / f"agent-{sub}.jsonl" if sub else base / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as out:
            out.write(text)
        return path

    def journal(self, initiative: str, *tickets: str) -> None:
        path = self.xdg / "cos-ticket-workers" / initiative / "tickets.db"
        path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE tickets (ticket TEXT PRIMARY KEY,title TEXT,body TEXT,priority TEXT,"
                "updated TEXT,observed TEXT)"
            )
            db.executemany("INSERT INTO tickets (ticket) VALUES (?)", [(t,) for t in tickets])

    def populate(self) -> None:
        im = str(self.home / "initiatives" / "shop")
        self.transcript(
            "im",
            IM_SID,
            lines(
                {"type": "agent-setting", "agentSetting": "initiative-manager"},
                assistant("a1", 3600, cwd=im),
                assistant("a2", 1800, cwd=im),
            ),
        )
        self.transcript("im", IM_SID, lines(assistant("sa1", 1000)), sub="x1")
        work = str(self.shop_repo / ".worktrees" / "shop-12")
        self.transcript("work", TICKET_SID, lines(assistant("t1", 600, cwd=work, read=900_000)))
        self.transcript("old", SHOP_SID, lines(assistant("o1", 40 * 86400, cwd=str(self.shop_repo))))
        self.transcript("lost", LOST_SID, lines(assistant("l1", 60, "gpt-x", cwd="/elsewhere")))
        self.journal("shop", "SHOP-3")
        ledger.note(self.home, NOW, session=MGR_SID, role="manager", space="manager", tab="manager")
        self.transcript("mgr", MGR_SID, lines(assistant("g1", 100, cwd=str(self.home), out=2_000_000)))

    def collect(self, window: str = "7d", since: str = "", initiative: str = "") -> report.Report:
        return service.collect(self.home, self.env, NOW, service.Ask(window, since, initiative), {})


class Prices(unittest.TestCase):
    def test_each_kind_at_its_rate(self) -> None:
        t = prices.Tokens(input=1_000_000, output=1_000_000, write_5m=1_000_000, write_1h=1_000_000, read=1_000_000)
        self.assertAlmostEqual(prices.cost("claude-opus-5-5", t), 4 + 20 + 5 + 8 + 0.20)
        self.assertAlmostEqual(prices.cost("claude-sonnet-4-5-20250929", prices.Tokens(input=1_000_000)), 3)

    def test_no_price_is_unknown_not_a_guess(self) -> None:
        self.assertIsNone(prices.cost("gpt-unknown", prices.Tokens(input=5)))
        self.assertIsNone(prices.cost("claude-opus-5-5", prices.Tokens(input=5, write_unknown=1)))
        self.assertIsNone(prices.cost("claude-opus-4-8", prices.Tokens(input=5), "fast"))

    def test_modifiers(self) -> None:
        m = prices.Tokens(input=1_000_000)
        self.assertAlmostEqual(prices.cost("claude-opus-5-5", m, "fast"), 8)
        self.assertAlmostEqual(prices.cost("claude-opus-5-5", m, "us"), 4.4)
        self.assertAlmostEqual(prices.cost("claude-opus-4-5", m, "us"), 5)
        self.assertAlmostEqual(prices.cost("claude-haiku-5-5", m, "long"), 0.5)


class Scan(Fixture):
    def test_a_streamed_message_counts_once_and_text_is_not_kept(self) -> None:
        cwd = str(self.shop_repo)
        self.transcript(
            "shop",
            SHOP_SID,
            lines(assistant("m1", 60, cwd=cwd), assistant("m1", 60, cwd=cwd), assistant("m2", 30, cwd=cwd)),
        )
        [log] = scan.update(0, self.roots, self.index)
        self.assertEqual(sum(b[0] for b in log.buckets.values()), 2)
        self.assertEqual(log.cwd, cwd)
        self.assertNotIn("secret", (self.index / "index-v1.json").read_text())

    def test_reads_only_what_was_appended_and_waits_for_a_whole_line(self) -> None:
        path = self.transcript("shop", SHOP_SID, lines(assistant("m1", 60)))
        partial = json.dumps(assistant("m2", 30))
        with path.open("a") as out:
            out.write(partial[:20])
        [log] = scan.update(0, self.roots, self.index)
        self.assertEqual(sum(b[0] for b in log.buckets.values()), 1)
        with path.open("a") as out:
            out.write(partial[20:] + "\n")
        [log] = scan.update(0, self.roots, self.index)
        self.assertEqual(sum(b[0] for b in log.buckets.values()), 2)
        self.assertEqual(log.offset, path.stat().st_size)

    def test_a_replaced_file_is_read_again(self) -> None:
        path = self.transcript("shop", SHOP_SID, lines(assistant("m1", 60), assistant("m2", 50)))
        scan.update(0, self.roots, self.index)
        path.unlink()
        self.transcript("shop", SHOP_SID, lines(assistant("m9", 10)))
        [log] = scan.update(0, self.roots, self.index)
        self.assertEqual(sum(b[0] for b in log.buckets.values()), 1)

    def test_modifiers_are_kept_for_pricing(self) -> None:
        big, small = {"read": 150_000}, {"read": 10}
        self.transcript(
            "shop",
            SHOP_SID,
            lines(
                assistant("h1", 60, "claude-haiku-5-5", **big),
                assistant("h2", 50, "claude-haiku-5-5", **small),
                assistant("f1", 40, speed="fast", inference_geo="us"),
            ),
        )
        [log] = scan.update(0, self.roots, self.index)
        self.assertEqual({k.split("|")[2] for k in log.buckets}, {"long", "", "fast,us"})

    def test_subagent_pi_and_codex(self) -> None:
        self.transcript("shop", SHOP_SID, lines(assistant("s1", 20)), sub="abc")
        pi = self.roots.pi / "--src-shop--" / f"2026-03-10T10-00-00-000Z_{IM_SID}.jsonl"
        pi.parent.mkdir(parents=True)
        pi.write_text(
            lines(
                {"type": "session", "id": IM_SID, "cwd": str(self.shop_repo)},
                {
                    "type": "message",
                    "id": "e1",
                    "timestamp": stamp(40),
                    "message": {
                        "role": "assistant",
                        "model": "claude-opus-5-5",
                        "usage": {"input": 5, "output": 7, "cacheRead": 9, "cacheWrite": 0},
                    },
                },
            )
        )
        codex = self.roots.codex / "2026" / "03" / "10" / f"rollout-2026-03-10T10-00-00-{TICKET_SID}.jsonl"
        codex.parent.mkdir(parents=True)

        def total(i: int, c: int, o: int) -> dict:
            usage = {"input_tokens": i, "cached_input_tokens": c, "output_tokens": o}
            info = {"total_token_usage": usage}
            return {"type": "event_msg", "timestamp": stamp(30), "payload": {"type": "token_count", "info": info}}

        codex.write_text(
            lines(
                {"type": "session_meta", "payload": {"id": TICKET_SID, "cwd": "/x"}},
                {"type": "turn_context", "payload": {"model": "gpt-test"}},
                total(100, 40, 10),
                total(100, 40, 10),
                total(250, 140, 30),
            )
        )
        logs = {log.harness: log for log in scan.update(0, self.roots, self.index)}
        self.assertEqual(logs["claude-code"].parent, SHOP_SID)
        self.assertEqual(logs["pi"].session, IM_SID)
        [(key, bucket)] = logs["codex"].buckets.items()
        self.assertIn("|gpt-test|", key)
        self.assertEqual(bucket[:7], [2, 110, 30, 0, 0, 0, 140])
        self.assertEqual(logs["codex"].cwd, "/x")


class Places(Fixture):
    def records(self, **kw: object) -> places.Records:
        def folders(cwd: str) -> str:
            return "shop" if cwd.startswith(str(self.shop_repo)) else ""

        base: dict[str, object] = {
            "home": self.home,
            "ims": {"shop": self.home / "initiatives" / "shop"},
            "folders": folders,
            "ledger": {},
            "agents": {},
            "jobs": {},
            "trace": {},
            "live": {},
            "tickets": {"shop": {"shop-3"}},
        }
        base.update(kw)
        return places.Records(**base)

    def test_the_first_record_that_knows_wins(self) -> None:
        recs = self.records(
            ledger={SHOP_SID: {"role": "agent", "initiative": "shop", "space": "shop", "tab": "pricing"}},
            trace={SHOP_SID: {"who": "manager"}, IM_SID: {"who": "im:blog", "where": "blog / manager"}},
            jobs={TICKET_SID: ("blog", "writer", "2026-03-10-post")},
        )
        self.assertEqual(
            places.place(SHOP_SID, "", "", recs), places.Place("shop", places.AGENT, "shop / pricing", "hub")
        )
        self.assertEqual(places.place(IM_SID, "", "", recs).initiative, "blog")
        self.assertEqual(
            places.place(TICKET_SID, "", "", recs),
            places.Place("blog", "specialist (writer)", "2026-03-10-post", "job"),
        )

    def test_launch_ticket_folder_and_unattributed(self) -> None:
        recs = self.records()
        self.assertEqual(places.place(MGR_SID, str(self.home), "manager", recs).role, places.MANAGER)
        im = places.place(IM_SID, str(self.home / "initiatives" / "shop"), "initiative-manager", recs)
        self.assertEqual((im.initiative, im.role), ("shop", places.IM))
        worker = places.place(TICKET_SID, str(self.shop_repo / ".worktrees" / "shop-12"), "", recs)
        self.assertEqual((worker.role, worker.label, worker.basis), (places.TICKET, "SHOP-12", "ticket"))
        self.assertEqual(places.place(SHOP_SID, str(self.shop_repo), "", recs).role, places.UNRECORDED)
        self.assertEqual(places.place(LOST_SID, "/elsewhere", "", recs).initiative, places.UNATTRIBUTED)
        self.assertEqual(places.place(LOST_SID, str(self.home), "", recs).initiative, places.UNATTRIBUTED)

    def test_an_agent_the_hub_left_without_initiative_goes_by_its_folder(self) -> None:
        recs = self.records(
            ledger={SHOP_SID: {"role": "agent", "initiative": "", "tab": "pricing"}},
            live={LOST_SID: {"cos.session": LOST_SID, "cos.role": "agent"}},
        )
        shop = places.place(SHOP_SID, str(self.shop_repo), "", recs)
        self.assertEqual((shop.initiative, shop.role, shop.basis), ("shop", places.AGENT, "hub"))
        self.assertEqual(places.place(LOST_SID, "/elsewhere", "", recs).initiative, places.PORTFOLIO)

    def test_ledger_merges_lines(self) -> None:
        self.assertTrue(ledger.note(self.home, NOW, session=SHOP_SID, role="agent", initiative="shop", tab="a"))
        self.assertFalse(ledger.note(self.home, NOW, role="agent"))
        ledger.note(self.home, NOW, session=SHOP_SID, tab="b", secret="dropped")
        self.assertEqual(
            {k: v for k, v in ledger.read(self.home)[SHOP_SID].items() if k != "t"},
            {"session": SHOP_SID, "role": "agent", "initiative": "shop", "tab": "b"},
        )


class Report(Fixture):
    def test_groups_shares_and_what_is_expensive(self) -> None:
        self.populate()
        data = self.collect(window="7d")
        by_ini = {g.name: g for g in data.initiatives}
        self.assertEqual(set(by_ini), {"shop", places.PORTFOLIO, places.UNATTRIBUTED})
        roles = {r.name: r for r in by_ini["shop"].roles}
        self.assertEqual(set(roles), {places.IM, places.SUBAGENT, places.TICKET})
        self.assertEqual(roles[places.TICKET].top[0].label, "SHOP-12")
        self.assertEqual(by_ini[places.UNATTRIBUTED].unpriced_tokens, 6110)
        self.assertAlmostEqual(sum(g.share for g in data.initiatives), 1.0, places=3)
        self.assertEqual(data.top[0].role, places.MANAGER)
        self.assertEqual(data.tickets[0].ticket, "SHOP-12")
        why = {o.role: o.why for o in data.outliers}
        self.assertEqual(set(why), {places.MANAGER, places.TICKET})
        self.assertIn("runaway", why[places.MANAGER][0])
        self.assertIn("huge context", why[places.TICKET][0])
        said = text.render(data)
        self.assertIn("API-equivalent", said)
        self.assertIn("price unknown", said)
        self.assertNotIn("secret", json.dumps(asdict(data)) + said)

    def test_short_sessions_do_not_lower_the_runaway_bar(self) -> None:
        def session(sid: str, usd: float, calls: int) -> report.Session:
            spend = report.Spend(usd=usd, calls=calls)
            return report.Session(sid, "claude-code", places.Place("shop", places.IM, "", "hub"), own=spend)

        quick = [session(f"q{i}", 0.3, 3) for i in range(9)]
        working = [session(f"w{i}", usd, 200) for i, usd in enumerate((8.0, 10.0, 12.0, 9.0, 11.0))]
        found = report.build([*quick, *working, session("big", 24.0, 300)], "7d", 0.0)
        self.assertEqual([o.session for o in found.outliers], [])
        found = report.build([*quick, *working, session("big", 60.0, 300)], "7d", 0.0)
        self.assertEqual([o.session for o in found.outliers], ["big"])

    def test_window_and_initiative(self) -> None:
        self.populate()
        self.assertEqual(self.collect(window="30d", initiative="shop").sessions, 2)
        self.assertEqual(self.collect(since="2026-01-01", initiative="shop").sessions, 3)
        self.assertEqual(self.collect(window="today").window, "today")
        with self.assertRaises(ValueError):
            self.collect(window="1y")

    def test_background_runs_count_from_their_job_record(self) -> None:
        job = self.home / "owner" / "specialists" / "doctor" / "jobs" / "2026-03-10-feedback-1" / "job.json"
        job.parent.mkdir(parents=True)
        response = {
            "num_turns": 3,
            "usage": {"cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 100}},
            "modelUsage": {
                "claude-opus-5-5": {
                    "inputTokens": 1000,
                    "outputTokens": 500,
                    "cacheReadInputTokens": 0,
                    "cacheCreationInputTokens": 100,
                }
            },
        }
        job.write_text(
            json.dumps(
                {
                    "state": "closed",
                    "execution": "background",
                    "closed_at": stamp(60),
                    "usage": background.usage_numbers(response),
                }
            )
        )
        [group] = self.collect(window="today").initiatives
        self.assertEqual(group.roles[0].name, "background (doctor)")
        self.assertAlmostEqual(group.usd, (1000 * 4 + 500 * 20 + 100 * 8) / 1e6, places=6)

    def test_warm_call_is_fast(self) -> None:
        self.populate()
        self.collect(window="30d")
        started = time.monotonic()
        self.collect(window="30d")
        self.assertLess(time.monotonic() - started, 2.0)


class HubTool(Fixture):
    def session(self, role: str) -> SimpleNamespace:
        herdr = SimpleNamespace(available=lambda: False)
        return SimpleNamespace(
            role=role,
            manager_home=self.home,
            herdr=herdr,
            now=lambda: NOW,
            inst=SimpleNamespace(initiative="shop" if role == "initiative-manager" else ""),
        )

    def test_an_initiative_manager_sees_its_own_only(self) -> None:
        self.populate()
        with self.assertRaises(Refused):
            usage_tool.usage(self.session("initiative-manager"), initiative="blog")
        mine = json.loads(usage_tool.usage(self.session("initiative-manager"), output="json"))
        self.assertEqual({g["name"] for g in mine["initiatives"]}, {"shop"})
        every = json.loads(usage_tool.usage(self.session("manager"), output="json"))
        self.assertIn(places.PORTFOLIO, {g["name"] for g in every["initiatives"]})


if __name__ == "__main__":
    unittest.main()
