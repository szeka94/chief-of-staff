"""A Pi worker, Codex reviewers, and the native owner decision path on fake Herdr."""

from __future__ import annotations

import datetime as dt
import io
import json
import unittest

import test_pi_permission as fixtures


class DeliveryRoundTrip(unittest.TestCase):
    def test_delivery_and_exact_denial_on_an_idle_transition(self) -> None:
        for mode in ("mailbox", "both"):
            with self.subTest(mode=mode):
                fixture = fixtures.Permissions()
                fixture.setUp()
                try:
                    self.round_trip(fixture, mode)
                finally:
                    fixture.tearDown()
                    fixture.doCleanups()

    def round_trip(self, fixture: fixtures.Permissions, mode: str) -> None:
        if mode == "both":
            (fixture.home / "manager.toml").write_text('[hub]\nmessages = "both"\n', encoding="utf-8")
        fixture.hub(fixture.home, "t1", channel=False).register()
        reviewer = fixture.hub(fixture.shop, "t2", channel=False)
        reviewer.register()
        worker = fixture.pi_hub("t3", fixtures.SESSION)
        fixture.agent = worker
        self.set_apps(fixture)
        self.advertise(reviewer)
        call = {"tool": "read", "input": {"path": str(fixture.folder / "sample.txt")}}
        request = fixture.request(fixture.check(call)["denial"], scope="once")
        fixture.herdr.label("t2", {"cos.permission-review": ""})

        fixture.herdr.statuses.update(t2="working", t3="working")
        outbound = "Please check the synthetic delivery."
        inbound = "Synthetic progress update."
        self.assertIn("queued", reviewer.send("t3", outbound, kind="fyi").lower())
        self.assertIn("queued", worker.send("t2", inbound, kind="fyi").lower())
        reviewer.dispatch.run_once()
        self.assertEqual(fixture.herdr.sent, [])

        fixture.herdr.statuses.update(t2="idle", t3="done")
        fixture.t[0] += 60
        reviewer.dispatch.run_once()
        self.assertEqual(self.typed(fixture, "t3", outbound), 1)
        self.assertEqual(self.typed(fixture, "t2", inbound), 1)
        self.assertEqual(self.typed(fixture, "t2", request), 0)
        pending = fixtures.policy.record(fixture.spool.root, "requests", request)
        self.assertEqual(pending["reviewer"], "t2")

        result = io.StringIO()
        server = fixtures.cos_mcp.Server(worker, out=result)
        ready = server.handle(
            {
                "method": "claude/channel/ready",
                "id": 2,
                "params": {"session": fixtures.SESSION},
            }
        )
        self.assertEqual(ready["result"], {})
        self.assertTrue(server.ready.is_set())
        reviewer.dispatch.run_once()
        worker.dispatch.run_once()
        self.assertEqual(self.typed(fixture, "t3", outbound), 1)
        self.assertEqual(self.typed(fixture, "t2", inbound), 1)
        self.assertNotIn(outbound, result.getvalue())

        self.deny_in_attention(fixture, reviewer, request, call, result)
        if mode == "both":
            self.additional_denials(fixture, reviewer, result)

    def additional_denials(
        self,
        fixture: fixtures.Permissions,
        reviewer: fixtures.cos_mcp.Hub,
        output: io.StringIO,
    ) -> None:
        for index in range(3):
            call = {"tool": "read", "input": {"path": str(fixture.folder / f"note-{index}.txt")}}
            denial = fixture.check(call)["denial"]
            reply = fixture.agent.request_permission(denial, why="Read a test fixture.", scope="once")
            self.assertIn("the owner", reply)
            request, *_ = reply.split()
            self.deny_in_attention(fixture, reviewer, request, call, output)
        self.assertEqual(len([line for line in output.getvalue().splitlines() if "did not allow" in line]), 4)

    def deny_in_attention(
        self,
        fixture: fixtures.Permissions,
        reviewer: fixtures.cos_mcp.Hub,
        request: str,
        call: dict[str, object],
        output: io.StringIO,
    ) -> None:
        reviewer.permission_pass()
        item, _ = fixture.owner_item()
        self.assertEqual(item["policy_request"]["id"], request)
        token = fixture.user / fixtures.attention.TOKEN
        if not token.exists():
            fixtures.attention.make_token(token)
        offset = output.tell()
        response = fixtures.attention.respond(
            fixture.home,
            fixtures.attention.queue_dir(fixture.home),
            item["id"],
            {"choice": "Not yet"},
            False,
            "panel",
            fixture.herdr,
            fixture.spool,
            now=dt.datetime.fromtimestamp(fixture.t[0]).astimezone(),
            panel_token=fixtures.attention.read_token(token),
            panel_token_path=token,
        )
        self.assertIn("did not allow", response)
        fixture.agent.dispatch.run_once()
        fixture.agent.dispatch.run_once()
        replies = [json.loads(line) for line in output.getvalue()[offset:].splitlines()]
        denied = [msg for msg in replies if "did not allow" in msg.get("params", {}).get("content", "")]
        self.assertEqual(len(denied), 1, replies)
        closed = fixtures.policy.record(fixture.spool.root, "requests", request)
        self.assertEqual(closed["state"], "deny")
        self.assertEqual(fixture.check_at(call), "deny")
        follow_up = f"Worker received the owner's denial for {request}."
        fixture.agent.send("t2", follow_up, kind="fyi")
        reviewer.dispatch.run_once()
        self.assertEqual(self.typed(fixture, "t2", follow_up), 1)

    @staticmethod
    def advertise(reviewer: fixtures.cos_mcp.Hub) -> None:
        server = fixtures.cos_mcp.Server(reviewer, out=io.StringIO())
        server.write(server.handle({"method": "tools/list", "id": 1}))

    @staticmethod
    def set_apps(fixture: fixtures.Permissions) -> None:
        snapshot = fixture.herdr.snapshot

        def live_apps():
            snap = snapshot()
            for tid, app in (("t1", "codex"), ("t2", "codex"), ("t3", "pi")):
                if tid in snap.live:
                    snap.live[tid]["agent"] = app
            return snap

        fixture.herdr.snapshot = live_apps

    @staticmethod
    def typed(fixture: fixtures.Permissions, target: str, fragment: str) -> int:
        return sum(tid == target and fragment in message for tid, message in fixture.herdr.sent)
