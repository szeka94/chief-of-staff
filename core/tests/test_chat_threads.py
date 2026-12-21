"""The chat's `threads` and `traffic`, and which session a thread id may ever read.

A thread is the manager or an initiative manager of this home's directory, in this home's place:
never a worker, another initiative's agent, a session a cursor names, or another place's agent.
"""

from __future__ import annotations

import gzip
import json
import os
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from chat import owner
from test_chat_read import FIXTURES, MGR, SHOP, WORKER, Home, Window, agent


class Threads(Home):
    def test_lists_the_manager_and_each_initiative_running_or_not(self) -> None:
        code, out = self.chat("threads")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["enabled"])
        rows = {t["id"]: t for t in out["threads"]}
        self.assertEqual(list(rows), ["manager", "acme", "blog", "shop"])
        self.assertEqual(
            rows["manager"],
            {
                "id": "manager",
                "title": "Manager",
                "role": "manager",
                "initiative": "",
                "agent": "t1",
                "running": True,
                "status": "working",
                "space": "👑 manager",
                "tab": "manager",
                "tab_id": "tab-t1",
                "app": "claude-code",
                "session": MGR,
                "open": 1,
            },
        )
        self.assertEqual(
            (rows["shop"]["agent"], rows["shop"]["app"], rows["shop"]["session"], rows["shop"]["open"]),
            ("t2", "pi", SHOP, 1),
        )
        for name in ("acme", "blog"):
            self.assertEqual(
                (
                    rows[name]["running"],
                    rows[name]["agent"],
                    rows[name]["status"],
                    rows[name]["tab_id"],
                    rows[name]["open"],
                ),
                (False, "", "", "", 0),
            )
        self.assertEqual(rows["blog"]["space"], "blog")
        self.assertEqual(
            {a["id"]: (a["role"], a["initiative"]) for a in out["team"]},
            {
                "t1": ("manager", ""),
                "t2": ("initiative-manager", "shop"),
                "t3": ("ticket-agent", "shop"),
                "t4": ("ticket-agent", "acme"),
            },
        )

    def test_a_thread_is_never_a_worker_or_another_initiatives_agent(self) -> None:
        self.assertEqual(self.read("acme")["state"], "stopped")  # t4 is acme's, but no initiative manager
        del self.windows["default"].agents["t2"]
        shop = self.read("shop")
        self.assertEqual((shop["state"], shop["events"]), ("stopped", []))  # t3 runs in shop's space
        for name in ("t3", "t4", "worker", "../manager", WORKER):
            code, out = self.chat("read", name, token=self.token)
            self.assertEqual(code, 1)
            self.assertIn("no thread", out["error"])

    def test_a_cursor_never_picks_the_session_read(self) -> None:
        out = self.read("shop", "--after", f"cc.{WORKER}.0")
        self.assertTrue(out["reset"])
        self.assertEqual(out["session"], SHOP)
        self.assertNotIn("MARKER-WORKER", json.dumps(out))

    def test_a_record_of_another_session_or_folder_is_refused(self) -> None:
        manager = self.windows["default"].agents["t1"]
        manager["labels"]["cos.session"] = WORKER  # its record is in shop's folder, not the manager's
        self.assertEqual(self.read("manager")["state"], "no-transcript")
        manager["labels"]["cos.session"] = MGR
        manager["cwd"] = "/work/ann/home2"  # the manager moved: the record is not its folder's
        self.assertEqual(self.read("manager")["state"], "no-transcript")
        manager["cwd"] = "/work/ann/home"
        text = self.claude_path.read_text(encoding="utf-8")
        self.claude_path.write_text(
            text.replace(f'"sessionId": "{MGR}"', f'"sessionId": "{WORKER}"', 3), encoding="utf-8"
        )
        self.assertEqual(self.read("manager")["state"], "no-transcript")  # rows of another session
        self.claude_path.unlink()
        self.claude_path.symlink_to(self.user / ".claude/projects/-work-ann-shop" / f"{WORKER}.jsonl")
        out = self.read("manager")
        self.assertEqual(out["state"], "no-transcript")
        self.assertNotIn("MARKER-WORKER", json.dumps(out))
        (self.spool / "sessions" / "t2").write_text(WORKER + "\n", encoding="utf-8")  # the pi bridge disagrees
        self.assertEqual(self.read("shop")["state"], "no-transcript")

    def test_a_claude_session_whose_hub_ended_is_read_from_its_hooks_record(self) -> None:
        manager = self.windows["default"].agents["t1"]
        manager["labels"] = {}  # its hub server ended: the labels went with it, the session runs on
        self.assertEqual(self.read("manager")["state"], "no-transcript")
        records = self.spool / "claude-sessions"
        records.mkdir()
        (records / "t1").write_text(MGR + "\n", encoding="utf-8")  # its SessionStart hook's record
        out = self.read("manager")
        self.assertEqual((out["state"], out["session"]), ("running", MGR))
        self.assertTrue(out["events"])
        code, rows = self.chat("threads")
        self.assertEqual(code, 0, rows)
        self.assertEqual({t["id"]: t["session"] for t in rows["threads"]}["manager"], MGR)
        (records / "t1").write_text(WORKER + "\n", encoding="utf-8")  # a record of another folder's session
        self.assertEqual(self.read("manager")["state"], "no-transcript")
        manager["labels"] = {"cos": "1", "cos.role": "manager", "cos.session": MGR}
        self.assertEqual(self.read("manager")["session"], MGR)  # a live hub's label comes first
        manager["labels"] = {}
        manager["app"] = "pi"  # the record is Claude Code's only
        (records / "t1").write_text(MGR + "\n", encoding="utf-8")
        self.assertEqual(self.read("manager")["state"], "no-transcript")

    def test_another_places_agents_are_never_read(self) -> None:
        other = self.home.parent / "other-home"
        self.make_home(other, '[machine]\nkey = "other"\n')
        code, out = self.chat("threads", home=other)
        self.assertEqual(code, 0, out)
        self.assertEqual([t["running"] for t in out["threads"]], [False] * 4)
        self.assertEqual(out["team"], [])
        self.assertEqual(self.read_in(other, "manager")["state"], "stopped")
        self.windows["cos-other"] = Window(
            {
                "t9": agent(
                    "shop",
                    "im",
                    "claude-code",
                    "/work/ann/other",
                    "idle",
                    cos_role="initiative-manager",
                    cos_initiative="shop",
                )
            }
        )
        self.assertEqual(self.read_in(other, "manager")["state"], "stopped")
        self.assertEqual(self.read_in(other, "shop")["state"], "no-transcript")
        self.assertEqual(self.read("manager")["state"], "running")

    def read_in(self, home: Path, thread: str) -> dict:
        code, out = self.chat("read", thread, token=self.read_token(home), home=home)
        self.assertEqual(code, 0, out)
        return out

    def test_chat_off_reads_nothing(self) -> None:
        (self.home / "manager.toml").write_text("[chat]\nenabled = false\n", encoding="utf-8")
        self.assertEqual(self.chat("threads"), (0, {"enabled": False, "threads": [], "team": []}))
        code, out = self.chat("read", "manager", token=self.token)
        self.assertEqual(code, 1)
        self.assertIn("chat is off", out["error"])
        _, out = self.chat("traffic", token=self.token)
        self.assertEqual((out["available"], out["messages"]), (False, []))
        self.assertIn("chat is off", out["reason"])

    def test_a_home_that_is_not_a_managers_is_refused(self) -> None:
        (self.home / "manager.toml").unlink()
        for command in ("threads", "read manager", "traffic"):
            code, out = self.chat(*command.split())
            self.assertEqual(code, 1)
            self.assertIn("not a manager's home", out["error"])


class Traffic(Home):
    def setUp(self) -> None:
        super().setUp()
        self.log = self.home / ".signals" / "bus" / "log"
        self.log.mkdir(parents=True)
        shutil.copy(FIXTURES / "bus-2026-12.jsonl", self.log / "2026-12.jsonl")
        with gzip.open(self.log / "2026-10.jsonl.gz", "wb") as packed:
            packed.write((FIXTURES / "bus-2026-10.jsonl").read_bytes())

    def traffic(self, *argv: str, token: str | None = "") -> dict:
        """`token`: what is on stdin; "" for the window's own, None for no stdin token at all."""
        code, out = self.chat("traffic", *argv, token=self.token if token == "" else token)
        self.assertEqual(code, 0, out)
        return out

    def test_the_owner_sees_the_messages_without_bodies(self) -> None:
        out = self.traffic()
        self.assertEqual((out["available"], out["reason"], out["cursor"]), (True, "", 6))
        self.assertEqual(
            out["messages"],
            [
                {
                    "seq": 1,
                    "at": "2026-10-22T11:00:00+00:00",
                    "from": "t1",
                    "to": "im.blog",
                    "kind": "message",
                    "title": "Draft ready?",
                },
                {
                    "seq": 3,
                    "at": "2026-12-01T11:01:00+00:00",
                    "from": "t1",
                    "to": "im.shop",
                    "kind": "request",
                    "title": "Price check",
                },
                {
                    "seq": 5,
                    "at": "2026-12-01T11:02:00+00:00",
                    "from": "t2",
                    "to": "manager",
                    "kind": "report",
                    "title": "Prices done",
                },
                {
                    "seq": 6,
                    "at": "2026-12-01T11:03:00+00:00",
                    "from": "t3",
                    "to": "",
                    "kind": "message",
                    "title": "Build done",
                },
            ],
        )
        self.assertNotIn("MARKER", json.dumps(out))

    def test_later_reads_go_on_from_the_cursor(self) -> None:
        newest = self.traffic("--limit", "1")
        self.assertEqual(([m["seq"] for m in newest["messages"]], newest["cursor"]), ([6], 6))
        out = self.traffic("--after", "2", "--limit", "1")
        self.assertEqual(([m["seq"] for m in out["messages"]], out["cursor"]), ([3], 3))
        out = self.traffic("--after", "3")
        self.assertEqual(([m["seq"] for m in out["messages"]], out["cursor"]), ([5, 6], 6))
        self.assertEqual(self.traffic("--after", "6")["messages"], [])

    def test_progress_requires_the_owner_token_even_without_a_bus_log(self):
        import worklog

        shutil.rmtree(self.log.parent)
        worklog.record(
            self.home, worklog.Update("progress", "", "shop", "t2", "s", True,
            state="working", summary="Private work", next_step="", at="2026-12-01T11:03:00+00:00"),
        )
        self.assertEqual(self.traffic(token="wrong")["work"], [])
        self.assertEqual(self.traffic()["work"][0]["summary"], "Private work")

    def test_unavailable_without_the_token_or_a_log(self) -> None:
        made_up = self.home.parent / "made-up"
        made_up.mkdir()
        (made_up / owner.READ_FILE).write_text("made-up\n", encoding="utf-8")
        for token, env in ((None, {}), ("wrong", {}), ("made-up", {"HERDR_APP_HOME": str(made_up)})):
            with patch.dict(os.environ, env):
                out = self.traffic(token=token)
            self.assertEqual((out["available"], out["messages"]), (False, []))
            self.assertIn("token", out["reason"])
        shutil.rmtree(self.log.parent)
        out = self.traffic()
        self.assertFalse(out["available"])
        self.assertIn("no bus log", out["reason"])

    def test_a_time_no_clock_can_hold_leaves_the_row_without_one(self) -> None:
        with (self.log / "2026-12.jsonl").open("a", encoding="utf-8") as f:
            for seq, ts in ((7, "1e30"), (8, "-1e30"), (9, "Infinity"), (10, "NaN"), (11, '"soon"')):
                row = '"seq": {}, "ts": {}, "from": "t1", "to": "manager", "kind": "report", "title": "Odd time {}"'
                f.write('{"type": "message", ' + row.format(seq, ts, seq) + "}\n")
        out = self.traffic("--after", "6")
        self.assertEqual((out["available"], out["reason"], out["cursor"]), (True, "", 11))
        self.assertEqual(
            [(m["seq"], m["at"], m["title"]) for m in out["messages"]], [(n, "", f"Odd time {n}") for n in range(7, 12)]
        )

    def test_a_broken_log_says_so(self) -> None:
        with (self.log / "2026-12.jsonl").open("a", encoding="utf-8") as f:
            f.write('{"type": "message"}\n')
        out = self.traffic()
        self.assertFalse(out["available"])
        self.assertIn("can't be read", out["reason"])


if __name__ == "__main__":
    import unittest

    unittest.main()
