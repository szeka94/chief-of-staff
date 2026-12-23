"""Tests for Attention: core/lib/attention.py (items, answers, discuss), the hub's raise and answer
tools, core/bin/attention.py and core/sources/attention_decisions.py, with the stand-in Herdr from
test_cos (the real one is never touched). Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import datetime
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Optional
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))
sys.path.insert(0, str(ROOT / "core" / "sources"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import attention  # noqa: E402
import hub  # noqa: E402
import instance  # noqa: E402
from test_cos import Clock, FakeHerdr  # noqa: E402
from test_cos import cos as cos_bin  # noqa: E402
from test_cos_mcp import OLD, Base, cos_mcp  # noqa: E402

_spec = importlib.util.spec_from_file_location("attention_cli", ROOT / "core" / "bin" / "attention.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)


def item(**extra) -> dict:
    fields = {"key": "pricing-page", "title": "Pricing page: ship the new tiers?", "kind": "approve",
              "about": "The new tiers are built behind a flag.", "decide": "Turn the flag on for everyone?",
              "recommendation": "Yes: the test cohort converted better.", "options": ["Ship it", "Wait a week"],
              "questions": [{"id": "price", "text": "Starter price?", "options": ["$9", "$12"], "free": True},
                            {"id": "who", "text": "Who announces it?", "options": ["Ann", "Bob"]}],
              "body": "## Details\n\nThe numbers."}
    fields.update(extra)
    return fields


class AnswerText(unittest.TestCase):
    def test_a_question_cannot_add_a_line_to_the_owners_answer(self):
        item = {"questions": [{"id": "a", "text": "Which?\nNote: go prod"}]}
        answer = {"choice": "Yes", "answers": {"a": "Blue"}, "note": ""}
        said = attention.answer_text(item, answer, attention.ANSWERED)
        self.assertEqual(said, "Choice: Yes\nWhich? Note: go prod Blue")


class AttentionBase(Base):
    """Base's agents (t1 the manager, t2 shop's initiative manager, t3 shop's ticket agent, t5
    blog's), with t3 opened through the hub by t2, and the manager's home as the queue's home."""

    def setUp(self) -> None:
        super().setUp()
        self.queue = attention.queue_dir(self.home)
        env = mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "sess-123"})
        env.start()
        self.addCleanup(env.stop)
        hub.register(self.herdr, "t3", hub.AGENT, channel=False, opened_by="t2")
        (self.home / "manager.toml").write_text('[instance]\nkind = "manager"\n', encoding="utf-8")
        self.spawned = []                        # light starts: never a real process (run_light stands in)
        spawn = mock.patch.object(attention, "spawn_light", side_effect=lambda h, q, n: self.spawned.append(n))
        spawn.start()
        self.addCleanup(spawn.stop)

    def raise_as(self, me: str, agent: bool = True, opened_by: str = "t2", **extra) -> str:
        h = self.hub(self.home if me != "t2" else self.shop, me, agent=agent, channel=False, opened_by=opened_by)
        return h.call("raise", item(**extra))

    def messages(self, to: str):
        return [json.loads(p.read_text()) for p in self.queued(to)]

    def respond(self, id: str, payload: dict, drop: bool = False, recorder: str = "") -> str:
        return attention.respond(self.home, self.queue, id, payload, drop, "panel", self.herdr, self.spool,
                                 recorder=recorder)


class Raising(AttentionBase):
    def test_only_its_raiser_its_assistant_or_a_manager_updates_an_open_item(self) -> None:
        def raiser(who: str, session: str = "", role: str = hub.AGENT) -> dict:
            return {"initiative": "shop", "role": role, "raised_by": who, "session": session}

        def title(who: dict, words: str) -> str:
            ident, _ = attention.raise_item(self.queue, item(title=words), who)
            return attention.load(self.queue, ident)[0]["title"]

        title(raiser("t3", "s3"), "Deploy to dev?")
        others = [raiser("t9", "s9"), raiser("t9"), raiser(""), raiser("", "", "other")]
        others.append(raiser("t9", "", "ticket-agent"))
        for other in others:
            with self.subTest(other), self.assertRaisesRegex(ValueError, "raised by t3, not you: pick another key"):
                title(other, "Deploy to production?")
        self.assertEqual(attention.items(self.queue)[0]["title"], "Deploy to dev?")
        im = raiser("t2", "", hub.INITIATIVE_MANAGER)
        for same in (raiser("t3", "after-clear"), raiser("t8", "after-clear"), im):
            with self.subTest(same):
                self.assertEqual(title(same, f"Deploy? {same}"[:60]), f"Deploy? {same}"[:60])
        with self.assertRaisesRegex(ValueError, "raised by t2, not you"):
            title(raiser("t3", "s3"), "Deploy to production?")

    def test_a_refused_update_leaves_the_grant_alone(self) -> None:
        grants = self.home / "grants"
        grants.mkdir()
        first = {"initiative": "shop", "role": hub.AGENT, "raised_by": "t3"}
        attention.raise_item(self.queue, item(), first)
        with mock.patch.object(attention.action_grants, "revoke") as revoke, self.assertRaises(ValueError):
            attention.raise_item(self.queue, item(), {**first, "raised_by": "t9"}, grant_folder=grants)
        revoke.assert_not_called()

    def test_raise_writes_the_item_and_records_who_raised_it(self) -> None:
        out = self.raise_as("t3")
        self.assertIn("raised shop.pricing-page", out)
        it, body = attention.load(self.queue, "shop.pricing-page")
        self.assertEqual((it["raised_by"], it["role"], it["initiative"], it["session"], it["opened_by"]),
                         ("t3", "agent", "shop", "sess-123", "t2"))
        self.assertEqual(it["hub_home"], str(self.home))
        self.assertEqual(it["folder"], os.getcwd())
        self.assertEqual(it["status"], "open")
        self.assertEqual(it["options"], ["Ship it", "Wait a week"])
        self.assertEqual(body, "## Details\n\nThe numbers.")
        text = Path(it["path"]).read_text()
        self.assertTrue(text.startswith("---\nkey: \"pricing-page\"\n"))

    def test_the_same_key_updates_the_item(self) -> None:
        self.raise_as("t3")
        first, _ = attention.load(self.queue, "shop.pricing-page")
        out = self.raise_as("t3", title="Pricing page: ship it now?")
        self.assertIn("updated shop.pricing-page", out)
        self.assertEqual(len(attention.items(self.queue)), 1)
        it, _ = attention.load(self.queue, "shop.pricing-page")
        self.assertEqual(it["title"], "Pricing page: ship it now?")
        self.assertEqual(it["created"], first["created"])

    def test_the_scope_is_the_initiative_or_the_manager(self) -> None:
        self.hub(self.home, "t1").call("raise", item(key="budget"))
        self.raise_as("t2", agent=False, opened_by="", key="budget")
        self.assertEqual(sorted(i["id"] for i in attention.items(self.queue)), ["manager.budget", "shop.budget"])

    def test_what_is_refused_and_why(self) -> None:
        h = self.hub(self.home, "t3", agent=True, channel=False, opened_by="t2")
        cases = {
            "kind must be one of": item(kind="urgent"),
            "key 'Pricing Page'": item(key="Pricing Page"),
            "allows no typed answer": item(questions=[{"id": "q", "text": "Why?", "options": []}]),
            "doesn't exist": item(file="/nowhere/at/all.md"),
            "absolute path": item(file="notes.md"),
            "decide is empty": item(decide=" "),
            "is there twice": item(options=["Yes", "Yes"]),
            "longer than 120": item(title="x" * 121),
        }
        for why, fields in cases.items():
            with self.subTest(why=why), self.assertRaises(Exception) as ctx:
                h.call("raise", fields)
            self.assertIn(why, str(ctx.exception))
        self.assertEqual(attention.items(self.queue), [])

    def test_a_file_must_exist_and_is_kept_absolute(self) -> None:
        doc = self.folder / "tiers.md"
        doc.write_text("# Tiers\n")
        self.raise_as("t3", file=str(doc))
        self.assertEqual(attention.load(self.queue, "shop.pricing-page")[0]["file"], str(doc))


class Answering(AttentionBase):
    """Every answer goes to the item's initiative manager (the manager, for an item of no initiative),
    naming the agent that raised it; never straight to that agent."""

    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t3")

    def closed(self, id: str = "shop.pricing-page") -> tuple:
        [path] = (self.queue / "closed").glob(f"{id}-*.md")
        return attention.loads(path.read_text()) + (path,)

    def test_the_answer_is_checked_against_the_item(self) -> None:
        bad = {
            "not one of the options": {"choice": "Maybe", "answers": {"price": "$9", "who": "Ann"}},
            "choose one of": {"answers": {"price": "$9", "who": "Ann"}},
            "has no answer": {"choice": "Ship it", "answers": {"price": "$9"}},
            "who: answer one of": {"choice": "Ship it", "answers": {"price": "$9", "who": "Carol"}},
            "no question nope": {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann", "nope": "x"}},
        }
        for why, payload in bad.items():
            with self.subTest(why=why), self.assertRaises(ValueError) as ctx:
                self.respond("shop.pricing-page", payload)
            self.assertIn(why, str(ctx.exception))
        self.assertEqual(len(attention.items(self.queue)), 1)       # still open

    def test_an_answer_goes_to_the_initiative_manager_naming_the_raiser(self) -> None:
        out = self.respond("shop.pricing-page", {"choice": "Ship it", "answers": {"price": "$10", "who": "Ann"},
                                                 "note": "Friday."})
        self.assertIn("Sent to t2 (initiative manager of shop), which relays it to t3", out)
        self.assertEqual(attention.items(self.queue), [])
        it, body, path = self.closed()
        self.assertEqual((it["status"], it["answered_via"]), ("answered", "panel"))
        self.assertEqual(it["answer"], {"choice": "Ship it", "answers": {"price": "$10", "who": "Ann"},
                                        "note": "Friday."})
        self.assertEqual(it["sent_to"], "t2 (initiative manager of shop)")
        self.assertTrue(it["delivered"])
        self.assertIn("## Answer", body)
        self.assertIn("Starter price? $10", body)
        # never straight to the raiser, t3: to t2, whose hub pushes it in (it listens on a channel)
        self.assertEqual((self.herdr.sent, self.queued("t3")), ([], []))
        [msg] = self.messages("t2")
        self.assertEqual((msg["from"], msg["kind"], msg["title"]), ("owner", "answer", "Pricing page: ship the new tiers?"))
        for want in ("The owner answered “Pricing page: ship the new tiers?” in Attention.", "Choice: Ship it",
                     "Note: Friday.", "Raised by: t3 (agent of shop, opened by t2), running now; its session sess-123",
                     f"The item: shop.pricing-page (key pricing-page), answered in {path}",
                     "Load the attention-answer skill", "relay this answer to t3 with send"):
            self.assertIn(want, msg["body"])
        text = hub.render(msg, typed=False, receiver_has_hub=True)
        self.assertTrue(text.startswith("answer from owner (the owner, through Attention)"))
        self.assertNotIn("Answer, if it needs one", text)

    def test_a_raiser_that_ended_is_named_with_its_session(self) -> None:
        self.herdr.dead.add(self.tab_id("review"))
        self.respond("shop.pricing-page", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        [msg] = self.messages("t2")
        self.assertIn("Raised by: t3 (agent of shop, opened by t2), which has ended; its session sess-123", msg["body"])
        self.assertIn("if it has ended, resume it, brief a worker, or do it yourself", msg["body"])

    def test_a_manager_without_a_channel_has_it_typed_in(self) -> None:
        self.herdr.labels["t2"]["cos.hub"] = "tools"
        self.respond("shop.pricing-page", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        to, text = self.herdr.sent[-1]
        self.assertEqual(to, "t2")
        self.assertTrue(text.startswith("[cos hub] answer from owner (the owner, through Attention)"))
        self.assertIn("Raised by: t3", text)

    def test_drop_needs_no_answer_and_says_so(self) -> None:
        self.respond("shop.pricing-page", {"note": "Not now."}, drop=True)
        it, body, _ = self.closed()
        self.assertEqual(it["status"], "dropped")
        self.assertIn("## Dropped", body)
        [msg] = self.messages("t2")
        self.assertEqual(msg["kind"], "dropped")
        self.assertIn("The owner dropped", msg["body"])
        self.assertIn("Dropped: the owner doesn't want to act on it.", msg["body"])

    def test_answering_twice_finds_no_open_item(self) -> None:
        self.respond("shop.pricing-page", {}, drop=True)
        with self.assertRaises(ValueError) as ctx:
            self.respond("shop.pricing-page", {}, drop=True)
        self.assertIn("no open item", str(ctx.exception))

    def test_a_key_raised_again_after_its_answer_opens_a_new_item(self) -> None:
        self.respond("shop.pricing-page", {}, drop=True)
        self.raise_as("t3")
        self.assertEqual([i["id"] for i in attention.items(self.queue)], ["shop.pricing-page"])

    def test_an_item_with_nothing_to_choose_needs_a_note(self) -> None:
        self.raise_as("t3", key="look", options=[], questions=[])
        with self.assertRaises(ValueError) as ctx:
            self.respond("shop.look", {})
        self.assertIn("write the answer in note", str(ctx.exception))
        self.respond("shop.look", {"note": "Looks fine."})

    def test_an_error_with_nothing_to_choose_is_done_with_no_note(self) -> None:
        self.raise_as("t3", key="hub", kind="error", options=[], questions=[])
        self.respond("shop.hub", {})
        [msg] = [m for m in self.messages("t2") if "shop.hub" in m["body"]]
        self.assertIn("Note: Done.", msg["body"])


class Routing(AttentionBase):
    """Which manager gets an answer: the item's initiative's, else the manager."""

    def test_an_item_of_no_initiative_goes_to_the_manager(self) -> None:
        self.raise_as("t6", opened_by="", key="tidy")                # t6 runs outside every initiative
        self.respond("other.tidy", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        [msg] = self.messages("t1")
        self.assertIn("Raised by: t6 (agent outside the initiatives), running now", msg["body"])
        self.assertIn("relay this answer to t6", msg["body"])
        self.assertEqual((self.queued("t6"), self.herdr.sent), ([], []))

    def test_an_initiative_without_an_initiative_manager_goes_to_the_manager(self) -> None:
        self.raise_as("t5", opened_by="", key="post")                # blog has no initiative manager
        out = self.respond("blog.post", {}, drop=True)
        self.assertIn("Sent to t1 (manager), which relays it to t5", out)
        self.assertEqual([m["kind"] for m in self.messages("t1")], ["dropped"])

    def test_the_manager_s_own_item_is_simply_its_answer(self) -> None:
        self.hub(self.home, "t1").call("raise", item(key="budget"))
        out = self.respond("manager.budget", {"choice": "Wait a week", "answers": {"price": "$9", "who": "Bob"}})
        self.assertIn("Sent to t1 (manager)", out)
        self.assertNotIn("relays", out)
        [msg] = self.messages("t1")
        self.assertIn("Raised by: you.", msg["body"])
        self.assertIn("You raised it: act on it", msg["body"])

    def test_an_initiative_manager_s_own_item_is_its_answer(self) -> None:
        self.raise_as("t2", agent=False, opened_by="", key="launch")
        self.respond("shop.launch", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        [msg] = self.messages("t2")
        self.assertIn("Raised by: you.", msg["body"])

    def test_its_own_item_from_a_session_since_restarted_is_still_its_own(self) -> None:
        self.raise_as("t2", agent=False, opened_by="", key="launch")
        record = attention.load(self.queue, "shop.launch")[0]
        attention.write(Path(record["path"]), {**{k: v for k, v in record.items() if k in attention.FIELDS},
                                               "raised_by": "t99"}, "")
        self.respond("shop.launch", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        self.assertIn("Raised by: you.", self.messages("t2")[0]["body"])


class Pending(AttentionBase):
    """When neither the initiative manager nor the manager runs, the answer waits; the first of the
    two whose session starts gets it, in order, once."""

    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t3")
        self.raise_as("t3", key="second")
        self.herdr.dead.update({self.tab_id("im"), self.tab_id("manager")})

    def answer(self, id: str = "shop.pricing-page") -> str:
        return self.respond(id, {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})

    def start_im(self):
        self.herdr.dead.discard(self.tab_id("im"))
        return self.hub(self.shop, "t2")

    def record(self, id: str) -> dict:
        [path] = (self.queue / "closed").glob(f"{id}-*.md")
        return attention.loads(path.read_text())[0]

    def test_it_waits_and_nothing_is_filed_or_sent(self) -> None:
        out = self.answer()
        self.assertIn("shop's initiative manager isn't running", out)
        self.assertIn("waits in", out)
        [entry] = attention.pending(self.queue)
        self.assertEqual((entry["for"], entry["initiative"]), ("initiative-manager", "shop"))
        rec = self.record("shop.pricing-page")
        self.assertIn("pending", rec["sent_to"])
        self.assertEqual(rec["delivered"], "")
        self.assertEqual((self.queued("t2"), self.queued("t3"), self.herdr.sent), ([], [], []))
        self.assertFalse((self.shop / "inbox").is_dir() and list((self.shop / "inbox").glob("*.md")))

    def test_its_session_starting_takes_them_in_order_once(self) -> None:
        self.answer()
        self.answer("shop.second")
        im = self.start_im()
        self.assertEqual(im.take_pending(), 2)
        self.assertEqual(attention.pending(self.queue), [])
        bodies = [m["body"] for m in self.messages("t2")]
        self.assertEqual(len(bodies), 2)
        self.assertIn("The item: shop.pricing-page", bodies[0])
        self.assertIn("The item: shop.second", bodies[1])
        self.assertIn("Raised by: t3 (agent of shop, opened by t2), running now", bodies[0])
        rec = self.record("shop.second")
        self.assertEqual(rec["sent_to"], "t2 (initiative manager of shop), when it started")
        self.assertTrue(rec["delivered"])
        self.assertEqual(im.take_pending(), 0)                     # once
        self.assertEqual(len(self.queued("t2")), 2)

    def test_its_hub_pushes_them_in(self) -> None:
        self.answer()
        im = self.start_im()
        im.take_pending()
        im.dispatch.run_once()
        [(content, meta)] = self.pushed["t2"]
        self.assertEqual((meta["sender"], meta["kind"]), ("owner", "answer"))
        self.assertIn("Raised by: t3", content)

    def test_only_a_manager_takes_it(self) -> None:
        self.answer()
        self.assertEqual(self.hub(self.home, "t3", agent=True, opened_by="t2").take_pending(), 0)
        self.assertEqual(self.shell("t2").take_pending(), 0)                        # no role of its own
        self.assertEqual(self.hub(self.home, "t5", agent=True).take_pending(), 0)
        self.assertEqual(len(attention.pending(self.queue)), 1)

    def test_the_manager_starting_first_takes_it(self) -> None:
        self.answer()
        self.answer("shop.second")
        self.herdr.dead.discard(self.tab_id("manager"))
        manager = self.hub(self.home, "t1")
        self.assertEqual(manager.take_pending(), 2)
        self.assertEqual(attention.pending(self.queue), [])
        bodies = [m["body"] for m in self.messages("t1")]
        self.assertIn("The item: shop.pricing-page", bodies[0])
        self.assertIn("The item: shop.second", bodies[1])
        self.assertIn("This answer is for shop's initiative manager, which isn't running, so it came to you.",
                      bodies[0])
        self.assertIn("relay it to t3, which runs", bodies[0])
        rec = self.record("shop.second")
        self.assertEqual(rec["sent_to"], "t1 (manager), for shop's initiative manager, which wasn't running")
        self.assertTrue(rec["delivered"])
        self.assertEqual(manager.take_pending(), 0)                # once
        self.assertEqual(self.start_im().take_pending(), 0)        # and never to both
        self.assertEqual(self.queued("t2"), [])

    def test_the_manager_leaves_a_running_initiative_manager_its_own(self) -> None:
        self.answer()
        self.herdr.dead.difference_update({self.tab_id("im"), self.tab_id("manager")})
        manager = self.hub(self.home, "t1")
        self.assertEqual(manager.take_pending(), 0)
        self.assertEqual(len(manager.left), 1)
        with mock.patch.object(hub, "discover", side_effect=AssertionError("looked again")):
            self.assertEqual(manager.take_pending(), 0)            # not looked at again
        self.assertEqual(self.hub(self.shop, "t2").take_pending(), 1)
        self.assertEqual(self.queued("t1"), [])
        manager.take_pending()
        self.assertEqual(manager.left, set())                      # forgotten once it is gone

    def test_two_hubs_reaching_for_it_together_deliver_it_once(self) -> None:
        self.answer()
        listed = attention.pending(self.queue)                     # both saw it waiting
        took = attention.take_pending(self.home, attention.MANAGER_ROLE, "", "t1", self.spool, absent={"shop"})
        with mock.patch.object(attention, "pending", return_value=listed):
            took += attention.take_pending(self.home, attention.IM_ROLE, "shop", "t2", self.spool)
        self.assertEqual(len(took), 1)
        self.assertEqual((len(self.queued("t1")), self.queued("t2")), (1, []))

    def test_the_manager_s_own_wait_for_it_too(self) -> None:
        self.hub(self.home, "t1").call("raise", item(key="budget"))
        self.herdr.dead.add(self.tab_id("manager"))
        out = self.respond("manager.budget", {}, drop=True)
        self.assertIn("the manager isn't running", out)
        self.herdr.dead.discard(self.tab_id("manager"))
        self.assertEqual(self.hub(self.home, "t1").take_pending(), 1)
        [msg] = self.messages("t1")
        self.assertIn("You raised it", msg["body"])

    def test_without_herdr_it_waits_too(self) -> None:
        with mock.patch.object(self.herdr, "available", return_value=False):
            out = self.answer()
        self.assertIn("Herdr isn't on PATH", out)
        self.assertEqual(self.start_im().take_pending(), 1)

    def test_the_session_takes_them_only_once_it_has_started(self) -> None:
        self.answer()
        im = self.start_im()
        server = cos_mcp.Server(im, out=io.StringIO())
        self.assertFalse(server.ready.is_set())
        server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertTrue(server.ready.is_set())

    def test_the_dispatcher_s_decision_waits_too(self) -> None:
        import dispatch
        (self.home / "dispatchers").mkdir()
        (self.home / "dispatchers" / "autopilot.py").write_text(
            "from dispatch import Dispatcher, Routing\n\n"
            "class Autopilot(Dispatcher):\n"
            "    def route(self, item, body, history):\n"
            "        return Routing('decided', {'note': 'Standing rule.'}, 'manager')\n", encoding="utf-8")
        (self.home / "manager.toml").write_text('[instance]\nkind = "manager"\n[attention]\ndispatcher = "autopilot"\n')
        self.raise_as("t3", key="look", options=[], questions=[])
        self.assertEqual(len(attention.pending(self.queue)), 1)
        self.start_im().take_pending()
        [msg] = self.messages("t2")
        self.assertIn("manager (Attention's decision dispatcher, for the owner) answered", msg["body"])
        self.assertEqual(dispatch.configured(self.home), "autopilot")


class ImDown(AttentionBase):
    """The initiative manager isn't running and the manager is: the answer goes to the manager now,
    saying whose it is and which case it looks like; nothing waits in pending/."""

    ANSWER = {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}}

    def setUp(self) -> None:
        super().setUp()
        self.herdr.dead.add(self.tab_id("im"))

    def body(self) -> str:
        [msg] = self.messages("t1")
        return msg["body"]

    def test_it_goes_to_the_manager_now(self) -> None:
        self.raise_as("t3")
        out = self.respond("shop.pricing-page", self.ANSWER)
        self.assertIn("Sent to t1 (manager, for shop's initiative manager, which isn't running)", out)
        self.assertEqual(attention.pending(self.queue), [])
        [path] = (self.queue / "closed").glob("shop.pricing-page-*.md")
        rec = attention.loads(path.read_text())[0]
        self.assertEqual(rec["sent_to"], "t1 (manager, for shop's initiative manager, which isn't running)")
        self.assertTrue(rec["delivered"])
        self.assertEqual((self.queued("t2"), self.queued("t3")), ([], []))
        body = self.body()
        for want in ("The owner answered", "Choice: Ship it",
                     "Raised by: t3 (agent of shop, opened by t2), running now; its session sess-123",
                     "This answer is for shop's initiative manager, which isn't running, so it came to you.",
                     "It looks like yours to do: relay it to t3, which runs, with send"):
            self.assertIn(want, body)

    def test_a_merge_looks_like_the_initiative_manager_s_work(self) -> None:
        self.raise_as("t3", kind="merge")
        self.herdr.dead.add(self.tab_id("review"))
        self.respond("shop.pricing-page", self.ANSWER)
        body = self.body()
        self.assertIn("Raised by: t3 (agent of shop, opened by t2), which has ended", body)
        self.assertIn("It looks like work for shop's initiative manager (a merge): start shop's initiative "
                      "manager with the task (`cos run shop manager`", body)
        self.assertIn("send it this answer, word for word", body)

    def test_its_own_item_needs_it(self) -> None:
        self.herdr.dead.discard(self.tab_id("im"))
        self.raise_as("t2", agent=False, opened_by="", key="launch", kind="question")
        self.herdr.dead.add(self.tab_id("im"))
        out = self.respond("shop.launch", self.ANSWER)
        self.assertNotIn("relays it", out)
        body = self.body()
        self.assertIn("Raised by: shop's initiative manager, which isn't running; its session sess-123", body)
        self.assertIn("(it raised the item itself)", body)

    def test_otherwise_the_manager_decides(self) -> None:
        self.raise_as("t3", kind="question")
        self.herdr.dead.add(self.tab_id("review"))
        self.respond("shop.pricing-page", self.ANSWER)
        self.assertIn("When the work is yours (file a ticket, tell an agent, a small action), do what the "
                      "answer says. When it needs shop's initiative manager", self.body())

    def test_a_drop_starts_nothing(self) -> None:
        self.raise_as("t3", kind="merge")
        self.respond("shop.pricing-page", {}, drop=True)
        [msg] = self.messages("t1")
        self.assertEqual(msg["kind"], "dropped")
        self.assertIn("A drop: nothing to start.", msg["body"])

    def test_the_manager_recording_it_is_told_to_act(self) -> None:
        self.raise_as("t3")
        out = self.hub(self.home, "t1").call("answer", {"id": "shop.pricing-page", **self.ANSWER})
        self.assertIn("Not sent: you are the manager and recorded it, and shop's initiative manager isn't running",
                      out)
        self.assertEqual((self.queued("t1"), attention.pending(self.queue)), ([], []))

    def test_with_the_initiative_manager_up_nothing_changes(self) -> None:
        self.herdr.dead.discard(self.tab_id("im"))
        self.raise_as("t3")
        self.assertIn("Sent to t2 (initiative manager of shop), which relays it to t3",
                      self.respond("shop.pricing-page", self.ANSWER))
        self.assertEqual(self.queued("t1"), [])


class CliAnswers(AttentionBase):
    """attention.py answer|drop: the owner's only with the panel's token; without it, a shell's."""

    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t3")
        for patch in (mock.patch.object(cli, "hub_parts", return_value=(self.herdr, self.spool)),
                      mock.patch.object(instance, "default_home", return_value=self.home),
                      mock.patch.object(attention, "read_token", return_value="panel-secret")):
            patch.start()
            self.addCleanup(patch.stop)

    def run_cli(self, *args: str, stdin: str = "") -> tuple:
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("sys.stdin", io.StringIO(stdin)):
            rc = cli.main(["--queue", str(self.queue), *args])
        return rc, json.loads(out.getvalue())

    def record(self) -> dict:
        [path] = (self.queue / "closed").glob("shop.pricing-page-*.md")
        return attention.loads(path.read_text())[0]

    def test_a_drop_from_a_shell_is_not_the_owner_s(self) -> None:
        rc, out = self.run_cli("drop", "shop.pricing-page", "--note", "Stale.")
        self.assertEqual(rc, 0)
        self.assertIn("recorded as a shell (attention.py)'s, not the owner's", out["ok"])
        rec = self.record()
        self.assertEqual((rec["answered_via"], rec["decided_by"]), ("cli", "a shell (attention.py)"))
        [msg] = self.messages("t2")
        self.assertNotIn("The owner", msg["body"])
        self.assertTrue(msg["body"].startswith("Not the owner: a shell (attention.py), from a shell, without the "
                                               "panel's click, dropped"))
        self.assertIn("Dropped by a shell (attention.py).", msg["body"])
        text = hub.render(msg, typed=False, receiver_has_hub=True)
        self.assertNotIn("the owner, through Attention", text)
        self.assertIn("a shell (attention.py), through Attention's CLI: not the owner", text)
        shown = self.hub(self.home, "t1").call("attention", {"state": "answered"})
        self.assertIn("dropped by a shell (attention.py) (cli)", shown)
        self.assertNotIn("by owner", shown)

    def test_an_answer_with_a_wrong_token_or_another_name(self) -> None:
        payload = json.dumps({"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        self.run_cli("answer", "shop.pricing-page", "--panel-token", "guessed", stdin=payload)
        self.assertEqual(self.record()["decided_by"], "a shell (attention.py)")
        self.raise_as("t3", key="second")
        self.run_cli("answer", "shop.second", "--by", "the release script", stdin=payload)
        [path] = (self.queue / "closed").glob("shop.second-*.md")
        self.assertEqual(attention.loads(path.read_text())[0]["decided_by"], "the release script")
        self.raise_as("t3", key="third")
        rc, out = self.run_cli("drop", "shop.third", "--by", "owner")
        self.assertEqual(rc, 1)
        self.assertIn("only the panel's click is the owner's", out["error"])
        self.assertEqual(len(attention.items(self.queue)), 1)          # still open

    def test_with_the_panel_s_token_it_is_the_owner_s(self) -> None:
        rc, out = self.run_cli("answer", "shop.pricing-page", "--panel-token", "panel-secret",
                               stdin=json.dumps({"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}}))
        self.assertEqual(rc, 0)
        self.assertNotIn("not the owner's", out["ok"])
        rec = self.record()
        self.assertEqual((rec["answered_via"], rec["decided_by"]), ("panel", "owner"))
        [msg] = self.messages("t2")
        self.assertTrue(msg["body"].startswith("The owner answered"))
        self.assertEqual(msg["from_desc"], "the owner, through Attention")


class Resume(AttentionBase):
    """attention.py resume: the raiser that has ended, in a new tab of its initiative's space."""

    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t3")
        self.respond("shop.pricing-page", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        popen = mock.patch.object(attention.subprocess, "Popen")      # never a real `hub.py confirm`
        self.popen = popen.start()
        self.addCleanup(popen.stop)

    def resume(self) -> dict:
        return attention.resume(self.home, self.queue, "shop.pricing-page", self.herdr, self.clock.sleep, self.clock)

    def test_a_running_raiser_is_sent_it_not_resumed(self) -> None:
        self.assertIn("t3 is running: send it the answer instead", self.resume()["error"])

    def test_an_ended_one_is_resumed_in_its_space_with_the_hub(self) -> None:
        self.herdr.dead.add(self.tab_id("review"))
        out = self.resume()
        command, args = self.herdr.calls[-1]
        self.assertEqual((command, args["space"], args["name"], args["folder"]),
                         ("tab.new", "sp-shop", "resumed: pricing-page", os.getcwd()))
        self.assertEqual(args["argv"][:4], ["sh", "-l", "--resume", "sess-123"])
        cfg = json.loads(next(a for a in args["argv"] if a.startswith("--mcp-config="))[len("--mcp-config="):])
        self.assertEqual(cfg["mcpServers"]["cos"]["args"][-3:], ["--agent", "--opened-by", "t2"])
        self.assertEqual((out["space"], out["tab"]), ("shop", "resumed: pricing-page"))
        self.assertTrue(out["opened"])
        self.popen.assert_called_once()
        self.assertNotIn("note", out)
        self.assertIn("already", self.resume()["error"])           # not twice

    def test_a_resumed_one_whose_settings_take_the_hub_away_is_said(self) -> None:
        self.herdr.dead.add(self.tab_id("review"))
        with mock.patch.object(attention.claude_worker, "without_hub", return_value="\nIt probably has no hub"):
            self.assertEqual(self.resume()["note"], "It probably has no hub")

    def test_without_a_session_it_says_so(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": ""}):
            self.raise_as("t3", key="other")
        self.respond("shop.other", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        self.herdr.dead.add(self.tab_id("review"))
        out = attention.resume(self.home, self.queue, "shop.other", self.herdr, self.clock.sleep, self.clock)
        self.assertIn("left no session id", out["error"])


class PendingSignal(AttentionBase):
    """attention_pending: the backstop when a manager doesn't start."""

    def setUp(self) -> None:
        super().setUp()
        spec = importlib.util.spec_from_file_location("attention_pending", ROOT / "core" / "sources" /
                                                      "attention_pending.py")
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.src = self.mod.AttentionPending()
        self.src.name, self.src.home, self.src.herdr = "attention_pending", self.home, self.herdr
        self.now = [time_now()]
        self.src.now = lambda: self.now[0]
        self.raise_as("t3")
        self.herdr.dead.update({self.tab_id("im"), self.tab_id("manager")})
        self.respond("shop.pricing-page", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})

    def test_it_says_so_once_after_fifteen_minutes(self) -> None:
        memory = {}
        self.assertEqual(self.src.poll(memory), [])
        self.now[0] += self.mod.WAIT + 1
        [line] = self.src.poll(memory)
        self.assertEqual((line.kind, line.level, line.tag), ("attention_pending", "important", "shop"))
        self.assertIn("“Pricing page: ship the new tiers?” has waited 15 min for shop's initiative manager, "
                      "which isn't running", line.text)
        self.assertIn("start shop's manager with it: `cos run shop manager`", line.action)
        self.assertEqual(self.src.poll(memory), [])                 # once

    def test_delivered_it_is_forgotten(self) -> None:
        memory = {}
        self.now[0] += self.mod.WAIT + 1
        self.src.poll(memory)
        self.herdr.dead.discard(self.tab_id("im"))
        self.hub(self.shop, "t2").take_pending()
        self.assertEqual(self.src.poll(memory), [])
        self.assertEqual(memory["said"], [])

    def test_a_running_manager_that_has_not_taken_it(self) -> None:
        self.herdr.dead.discard(self.tab_id("im"))
        self.now[0] += self.mod.WAIT + 1
        [line] = self.src.poll({})
        self.assertIn("which runs but hasn't taken it", line.text)
        self.assertIn("cos restart", line.action)

    def test_nothing_in_an_initiative_manager_s_home(self) -> None:
        self.src.home = self.shop
        self.now[0] += self.mod.WAIT + 1
        self.assertEqual(self.src.poll({}), [])

    def test_it_is_a_default_source(self) -> None:
        from watch import load_sources
        self.assertIn("attention_pending", [s.name for s in load_sources(ROOT / "core" / "sources")])


class AnswerTool(AttentionBase):
    """The hub's `answer`: an answer the owner gave in chat, recorded by an agent."""

    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t3")
        self.payload = {"id": "shop.pricing-page", "choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}}

    def test_who_may_record_an_answer(self) -> None:
        blog = self.hub(self.home, "t5", agent=True, channel=False)
        with self.assertRaises(Exception) as ctx:
            blog.call("answer", self.payload)
        self.assertIn("an agent sees its own items only", str(ctx.exception))
        out = self.hub(self.home, "t1").call("answer", self.payload)
        self.assertIn("Sent to t2 (initiative manager of shop), which relays it to t3", out)
        closed = next((self.queue / "closed").glob("*.md"))
        it = attention.loads(closed.read_text())[0]
        self.assertEqual((it["answered_via"], it["recorded_by"]), ("chat, recorded by t1", "t1"))

    def test_an_initiative_manager_answers_its_own_initiatives_items_only(self) -> None:
        self.hub(self.home, "t1").call("raise", item(key="budget"))
        im = self.hub(self.shop, "t2")
        with self.assertRaises(Exception) as ctx:
            im.call("answer", {**self.payload, "id": "manager.budget"})
        self.assertIn("is not shop's", str(ctx.exception))
        im.call("answer", self.payload)

    def test_an_initiative_manager_recording_it_is_not_sent_it_back(self) -> None:
        out = self.hub(self.shop, "t2").call("answer", self.payload)
        self.assertIn("Not sent: you are shop's initiative manager and recorded it; relay it to t3, which raised "
                      "it (the attention-answer skill)", out)
        self.assertEqual((self.queued("t2"), self.queued("t3"), self.herdr.sent), ([], [], []))
        closed = next((self.queue / "closed").glob("*.md"))
        self.assertEqual(attention.loads(closed.read_text())[0]["sent_to"], "t2 (initiative manager of shop, recorded it)")

    def test_the_raiser_recording_it_tells_its_initiative_manager_nothing_to_relay(self) -> None:
        out = self.hub(self.home, "t3", agent=True, channel=False, opened_by="t2").call("answer", self.payload)
        self.assertIn("Sent to t2", out)
        self.assertNotIn("relays it", out)
        self.assertEqual((self.queued("t3"), self.herdr.sent), ([], []))
        [msg] = self.messages("t2")
        self.assertIn("t3 recorded this answer itself, from the owner's chat with it: it has it. Nothing to relay",
                      msg["body"])

    def test_the_same_checks_as_the_panel(self) -> None:
        with self.assertRaises(Exception) as ctx:
            self.hub(self.home, "t1").call("answer", {**self.payload, "choice": "Maybe"})
        self.assertIn("not one of the options", str(ctx.exception))


class AttentionTool(AttentionBase):
    """The hub's `attention`: the list as each role may see it, the history, one item in full."""

    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t3")                                                  # shop.pricing-page, by t3
        self.hub(self.home, "t1").call("raise", item(key="budget"))          # manager.budget
        self.raise_as("t2", agent=False, opened_by="", key="launch")         # shop.launch, by shop's IM
        self.raise_as("t5", opened_by="", key="post")                        # blog.post, by blog's agent

    def ids(self, out: str) -> list:
        return sorted(line.split(" · ")[0] for line in out.splitlines() if " · " in line and line[0] != " ")

    def test_each_role_sees_what_it_may(self) -> None:
        self.assertEqual(self.ids(self.hub(self.home, "t1").call("attention", {})),
                         ["blog.post", "manager.budget", "shop.launch", "shop.pricing-page"])
        im = self.hub(self.shop, "t2")
        self.assertEqual(self.ids(im.call("attention", {})), ["shop.launch", "shop.pricing-page"])
        self.assertEqual(self.ids(self.hub(self.home, "t3", agent=True, channel=False, opened_by="t2")
                                  .call("attention", {})), ["shop.pricing-page"])
        self.assertEqual(self.ids(self.hub(self.home, "t5", agent=True, channel=False)
                                  .call("attention", {})), ["blog.post"])

    def test_the_initiative_filters_within_what_the_role_sees(self) -> None:
        self.assertEqual(self.ids(self.hub(self.home, "t1").call("attention", {"initiative": "blog"})),
                         ["blog.post"])
        with self.assertRaises(Exception) as ctx:
            self.hub(self.shop, "t2").call("attention", {"initiative": "blog"})
        self.assertIn("sees shop's items only", str(ctx.exception))
        self.assertIn("no open items of blog",
                      self.hub(self.home, "t3", agent=True, channel=False, opened_by="t2")
                      .call("attention", {"initiative": "blog"}))

    def test_an_item_shows_its_kind_initiative_title_raiser_age_and_state(self) -> None:
        out = self.hub(self.shop, "t2").call("attention", {})
        line = next(l for l in out.splitlines() if l.startswith("shop.pricing-page · "))
        self.assertEqual(line.split(" · ")[:4], ["shop.pricing-page", "approve", "shop", "open"])
        self.assertIn("raised by t3 (agent of shop, opened by t2)", line)
        self.assertTrue(line.endswith("now ago"))
        self.assertIn("  Pricing page: ship the new tiers?", out)
        self.assertTrue(out.startswith("2 open items of shop:"))

    def test_the_history_keeps_the_answer_and_who_gave_it(self) -> None:
        self.respond("shop.pricing-page", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"},
                                           "note": "Friday."})
        im = self.hub(self.shop, "t2")
        self.assertEqual(self.ids(im.call("attention", {})), ["shop.launch"])
        out = im.call("attention", {"state": "answered"})
        [closed] = self.ids(out)
        self.assertTrue(closed.startswith("shop.pricing-page-"))
        self.assertIn("answered by owner (panel)", out)
        self.assertIn("Choice: Ship it · Starter price? $9 · Who announces it? Ann · Note: Friday.", out)
        self.assertEqual(len(self.ids(im.call("attention", {"state": "all"}))), 2)
        it, _ = attention.loads(Path(attention.closed_items(self.queue)[0]["path"]).read_text())
        self.assertEqual((it["decided_by"], it["answered_via"]), ("owner", "panel"))

    def test_one_item_in_full_open_or_answered(self) -> None:
        t1 = self.hub(self.home, "t1")
        out = t1.call("attention", {"id": "shop.pricing-page"})
        self.assertIn("shop.pricing-page (open):", out)
        self.assertIn('kind: "approve"', out)
        self.assertIn("## Details", out)
        self.respond("shop.pricing-page", {}, drop=True)
        out = t1.call("attention", {"id": "shop.pricing-page"})             # the id it had: its newest answer
        self.assertIn("(dropped)", out)
        self.assertIn("## Dropped", out)
        closed = attention.closed_items(self.queue)[0]["id"]
        self.assertIn(f"{closed} (dropped)", t1.call("attention", {"id": closed}))
        with self.assertRaises(Exception) as ctx:
            t1.call("attention", {"id": "shop.nothing"})
        self.assertIn("no item shop.nothing", str(ctx.exception))

    def test_one_item_is_scoped_too(self) -> None:
        with self.assertRaises(Exception) as ctx:
            self.hub(self.shop, "t2").call("attention", {"id": "blog.post"})
        self.assertIn("is not shop's", str(ctx.exception))
        with self.assertRaises(Exception) as ctx:
            self.hub(self.home, "t5", agent=True, channel=False).call("attention", {"id": "shop.pricing-page"})
        self.assertIn("an agent sees its own items only", str(ctx.exception))

    def test_limit_and_a_bad_state(self) -> None:
        out = self.hub(self.home, "t1").call("attention", {"limit": 1})
        self.assertTrue(out.startswith("4 open items in every initiative, the newest 1:"))
        self.assertEqual(len(self.ids(out)), 1)
        with self.assertRaises(Exception):
            self.hub(self.home, "t1").call("attention", {"state": "closed"})


class Discuss(AttentionBase):
    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t3")

    def test_a_running_agent_is_shown_and_told(self) -> None:
        out = attention.discuss(self.home, self.queue, "shop.pricing-page", self.herdr, self.spool)
        self.assertEqual((out["show"], out["space"], out["tab"]), ("t3", "shop", "review"))
        msg = self.messages("t3")[-1]
        self.assertEqual((msg["from"], msg["kind"]), ("owner", "fyi"))
        self.assertIn("shop.pricing-page", msg["body"])

    def test_an_ended_agent_is_resumed_beside_the_item_with_the_hub(self) -> None:
        self.herdr.dead.add(self.tab_id("review"))
        out = attention.discuss(self.home, self.queue, "shop.pricing-page", self.herdr, self.spool)
        command, args = self.herdr.calls[-1]
        self.assertEqual(command, "terminal.open")
        self.assertEqual((args["place"], args["folder"]), ("right", os.getcwd()))
        argv = args["argv"]
        self.assertEqual(argv[:4], ["sh", "-l", "--resume", "sess-123"])     # shop's launcher is "sh -l"
        self.assertIn(hub.CHANNELS, argv)
        cfg = json.loads(next(a for a in argv if a.startswith("--mcp-config="))[len("--mcp-config="):])
        self.assertIn("--agent", cfg["mcpServers"]["cos"]["args"])
        self.assertEqual(cfg["mcpServers"]["cos"]["args"][-2:], ["--opened-by", "t2"])
        self.assertEqual(out["argv"], argv)

    def test_without_a_session_id_an_assistant_starts_instead(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": ""}):
            self.raise_as("t5", opened_by="", key="other")
        self.herdr.dead.add(self.tab_id("draft"))
        out = attention.discuss(self.home, self.queue, "blog.other", self.herdr, self.spool)
        self.assertEqual(out["assistant"], "new")
        self.assertEqual(self.herdr.calls[-1][0], "terminal.open")


class MovingHerdr(FakeHerdr):
    """FakeHerdr with Herdr's park, keep and adoption: `terminal.park` takes a terminal's pane away (a
    tab left with nothing closes, unless a mod pane holds it: `mod_tabs`); `terminal.keep` (and
    `terminal.open`) puts one in the focused pane's tab (`pane.focus`); setting herdr.space and
    herdr.tab on a terminal without a pane shows it there, in a tab remade with that id, last and
    unnamed, when it is gone. `stuck`: parking never finishes."""

    mod_tabs = ()
    mod_panes = {}               # a mod pane's id → its tab (the Attention pane)
    focused_tab = ""
    stuck = False
    exits = False                # terminal.open: its program exits at once (a launcher refusing its arguments)
    REFUSED = "claude-shop-pm: --resume refused: the initiative manager always starts a new session"

    def snapshot(self):
        snap = super().snapshot()
        for address in getattr(self, "finished", ()):
            snap.live.pop(address, None)
        return snap

    def where(self, address):
        for s in self.spaces:
            for t in s["tabs"]:
                for term in t["terminals"]:
                    if term["terminal"] == address:
                        return s, t, term
        return None

    def labels_of(self, address):
        out = dict(self.labels.get(address, {}))
        found = self.where(address)
        if found:
            out.update({"herdr.space": found[0]["id"], "herdr.tab": found[1]["id"]})
        return out

    def do(self, command, args):
        if command == "pane.focus":
            self.calls.append((command, args))
            if args.get("pane") in self.mod_panes:
                self.focused_tab = self.mod_panes[args["pane"]]
            else:
                found = next((f for f in (self.where(t["terminal"]) for s in self.spaces for tab in s["tabs"]
                                          for t in tab["terminals"]) if f and (f[2].get("pane") == args.get("pane")
                                          or f[2]["terminal"] == args.get("terminal"))), None)
                if found:
                    self.focused_tab = found[1]["id"]
            return {"ok": True}
        if command in ("terminal.keep", "terminal.open"):
            self.calls.append((command, args))
            tab = next(t for s in self.spaces for t in s["tabs"] if t["id"] == self.focused_tab)
            if command == "terminal.keep":
                address = args["terminal"]
                term = self.parked.pop(address)
            else:
                address, term = f"t-open{len(self.calls)}", {"terminal": f"t-open{len(self.calls)}", "status": None}
                if self.exits:
                    self.finished = getattr(self, "finished", set()) | {address}
                    self.screens[address] = f"\n{self.REFUSED}\n\n"
            tab["terminals"].append({**term, "pane": f"{command}:p:{address}"})
            return {"terminal": address} if command == "terminal.open" else {"pending": True}
        if command == "pane.close":
            self.calls.append((command, args))
            for s in self.spaces:
                for t in s["tabs"]:
                    t["terminals"] = [x for x in t["terminals"] if x.get("pane") != args["pane"]]
            return {"ok": True}
        if command == "terminal.park":
            self.calls.append((command, args))
            found = None if self.stuck else self.where(args["terminal"])
            if found:
                s, t, term = found
                t["terminals"].remove(term)
                self.parked[args["terminal"]] = term
                if not t["terminals"] and t["id"] not in self.mod_tabs:
                    s["tabs"].remove(t)
            return {"pending": True}
        if command == "tab.rename":
            self.calls.append((command, args))
            next(t for s in self.spaces for t in s["tabs"] if t["id"] == args["id"])["name"] = args["name"]
            return {"ok": True}
        return super().do(command, args)

    def label(self, address, labels):
        place = {k: labels.pop(k) for k in ("herdr.space", "herdr.tab") if k in labels}
        super().label(address, labels)
        if place and address in self.parked:
            space = next(s for s in self.spaces if s["id"] == place["herdr.space"])
            tab = next((t for t in space["tabs"] if t["id"] == place["herdr.tab"]), None)
            if tab is None:
                tab = {"id": place["herdr.tab"], "name": str(len(space["tabs"]) + 1), "terminals": []}
                space["tabs"].append(tab)
            tab["terminals"].append({**self.parked.pop(address), "pane": f"adopt:p:{address}"})
        return {"ok": True}


class SplitBase(AttentionBase):
    """The Attention pane (p-att) in the owner's tab (desk, in the manager's space), and t3's item."""

    def setUp(self) -> None:
        super().setUp()
        self.herdr.__class__ = MovingHerdr
        self.herdr.parked = {}
        self.herdr.mod_tabs = ("tb-desk",)
        self.herdr.mod_panes = {"p-att": "tb-desk"}       # the Attention pane, in the owner's tab
        self.manager_space = next(s for s in self.herdr.spaces if s["name"] == hub.MANAGER_SPACE)
        self.manager_space["tabs"].append({"id": "tb-desk", "name": "desk", "terminals": []})
        self.into = (self.manager_space["id"], "tb-desk")
        self.clock = Clock()
        self.raise_as("t3")

    def discuss(self, id: str = "shop.pricing-page", into=None, **kw):
        return attention.discuss(self.home, self.queue, id, self.herdr, self.spool,
                                 into=into or self.into, below="p-att", sleep=self.clock.sleep, clock=self.clock, **kw)

    def back(self):
        return attention.send_all_back(self.herdr, *self.into, sleep=self.clock.sleep, clock=self.clock)

    def tabs(self, space: str):
        s = next(s for s in self.herdr.spaces if s["name"] == space)
        return [(t["name"], [x["terminal"] for x in t["terminals"]]) for t in s["tabs"]]



class DiscussSplit(SplitBase):
    """Discuss with the Attention pane's tab and id: the running agent's terminal moves below the
    pane, and back."""

    def test_the_agent_moves_below_the_item_and_comes_back_where_it_was(self) -> None:
        review = self.tab_id("review")
        out = self.discuss()
        self.assertEqual(out["moved"], "t3")
        self.assertEqual(self.tabs(hub.MANAGER_SPACE), [("manager", ["t1"]), ("desk", ["t3"])])
        self.assertEqual(self.tabs("shop"), [("im", ["t2"]), ("web", ["t4"])])
        self.assertEqual(self.herdr.labels["t3"]["attention.tab"], review)
        self.assertEqual(self.herdr.labels["t3"]["attention.index"], "2")
        moves = [(c, a) for c, a in self.herdr.calls if c in ("terminal.park", "pane.focus", "terminal.keep")]
        self.assertEqual(moves[:3], [("terminal.park", {"terminal": "t3"}), ("pane.focus", {"pane": "p-att"}),
                                     ("terminal.keep", {"terminal": "t3", "place": "down"})])    # below the item
        self.assertEqual(moves[-1], ("pane.focus", {"pane": "terminal.keep:p:t3"}))            # Attila types at once
        rename = [a for c, a in self.herdr.calls if c == "pane.rename"]
        self.assertEqual(rename[-1]["name"], f"review · {attention.PANE_WARNING}")      # its header warns

        self.assertEqual(self.back(), ["t3"])
        self.assertEqual(self.tabs("shop"), [("im", ["t2"]), ("review", ["t3"]), ("web", ["t4"])])
        self.assertEqual(self.tab_id("review"), review)                  # the same tab id
        self.assertEqual(self.tabs(hub.MANAGER_SPACE), [("manager", ["t1"]), ("desk", [])])
        labels = self.herdr.labels["t3"]
        self.assertFalse([k for k in labels if k.startswith("attention.")])
        self.assertEqual((labels["cos"], labels["cos.role"]), ("1", hub.AGENT))    # its hub labels stay

    def test_the_agent_is_told_once_per_discussion(self) -> None:
        for _ in range(4):                                                # clicked again, already below
            self.assertEqual(self.discuss()["moved"], "t3")
        self.assertEqual(len([m for m in self.messages("t3") if m["title"].startswith("discussing:")]), 1)
        self.back()                                                        # ended: the next one tells again
        self.discuss()
        self.assertEqual(len([m for m in self.messages("t3") if m["title"].startswith("discussing:")]), 2)

    def test_an_agent_in_its_own_tab_is_told_once_too(self) -> None:
        shop = next(s for s in self.herdr.spaces if s["name"] == "shop")
        for _ in range(3):
            self.assertEqual(self.discuss(into=(shop["id"], self.tab_id("review")))["here"], "t3")
        self.assertEqual(len(self.messages("t3")), 1)

    def test_the_first_message_says_which_item_and_how_to_change_it(self) -> None:
        self.discuss()
        msg = self.messages("t3")[-1]
        self.assertEqual((msg["from"], msg["kind"]), ("owner", "fyi"))
        self.assertIn("id shop.pricing-page, key pricing-page", msg["body"])
        self.assertIn("raise it again with the hub's raise and the same key (pricing-page)", msg["body"])
        self.assertIn("Don't answer it for them", msg["body"])

    def test_an_agent_already_in_the_tab_stays_and_is_focused(self) -> None:
        shop = next(s for s in self.herdr.spaces if s["name"] == "shop")
        review = self.tab_id("review")
        out = self.discuss(into=(shop["id"], review))
        self.assertEqual(out["here"], "t3")
        self.assertNotIn("terminal.park", [c for c, _ in self.herdr.calls])
        self.assertIn(("pane.focus", {"terminal": "t3"}), self.herdr.calls)
        self.assertNotIn("attention.tab", self.herdr.labels["t3"])
        self.assertEqual(attention.send_all_back(self.herdr, shop["id"], review), [])       # nothing to send back

    def test_an_agent_already_there_goes_home_first(self) -> None:
        self.herdr.focused_tab = "tb-desk"
        self.assertEqual(attention.move_below(self.herdr, "t5", *self.into, pane="p-att", sleep=self.clock.sleep,
                                              clock=self.clock), "")
        self.assertEqual(self.tabs("blog"), [])
        self.assertEqual(self.discuss()["moved"], "t3")
        self.assertEqual(self.tabs("blog"), [("draft", ["t5"])])
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", ["t3"]))

    def test_a_second_move_keeps_the_first_home(self) -> None:
        review = self.tab_id("review")
        self.discuss()
        self.assertEqual(self.discuss()["moved"], "t3")                  # already there: stays
        self.assertEqual(self.herdr.labels["t3"]["attention.tab"], review)
        self.back()
        self.assertEqual(self.tabs("shop")[1], ("review", ["t3"]))

    def test_an_unnamed_tab_stays_unnamed(self) -> None:
        shop = next(s for s in self.herdr.spaces if s["name"] == "shop")
        shop["tabs"][1]["name"] = "2"                                     # Herdr calls it by its place
        self.discuss()
        self.assertNotIn("attention.name", self.herdr.labels["t3"])      # no name to give back
        self.back()
        self.assertNotIn("tab.rename", [c for c, _ in self.herdr.calls])
        self.assertEqual(self.tabs("shop")[1][1], ["t3"])

    def test_a_tab_with_other_panes_stays_and_takes_it_back(self) -> None:
        shop = next(s for s in self.herdr.spaces if s["name"] == "shop")
        shop["tabs"][1]["terminals"].append({"terminal": "t9", "status": None})
        self.discuss()
        self.assertEqual(self.tabs("shop")[1], ("review", ["t9"]))
        self.back()
        self.assertEqual(self.tabs("shop")[1], ("review", ["t9", "t3"]))
        self.assertNotIn("tab.move", [c for c, _ in self.herdr.calls])

    def test_an_ended_agent_is_resumed_below_and_closed_when_it_ends(self) -> None:
        self.herdr.dead.add(self.tab_id("review"))
        out = self.discuss()
        opened = out["opened"]
        focus, (command, args) = self.herdr.calls[-2], self.herdr.calls[-1]
        self.assertEqual(focus, ("pane.focus", {"pane": "p-att"}))
        self.assertEqual((command, args["place"]), ("terminal.open", "down"))
        self.assertEqual(self.herdr.labels[opened][attention.RESUMED], "tb-desk")
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", [opened]))
        self.assertEqual(self.back(), [opened])
        self.assertEqual(self.herdr.calls[-1], ("pane.close", {"pane": f"terminal.open:p:{opened}"}))
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", []))

    def test_another_discuss_replaces_a_resumed_one(self) -> None:
        self.herdr.dead.add(self.tab_id("review"))
        opened = self.discuss()["opened"]
        self.herdr.dead.discard(self.tab_id("review"))
        self.raise_as("t5", opened_by="", key="draft")
        self.assertEqual(self.discuss("blog.draft")["moved"], "t5")
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", ["t5"]))
        self.assertIn(("pane.close", {"pane": f"terminal.open:p:{opened}"}), self.herdr.calls)

    def test_when_it_can_not_move_the_window_shows_it(self) -> None:
        self.herdr.stuck = True
        out = self.discuss()
        self.assertEqual(out["show"], "t3")
        self.assertIn("still not done", out["why"])

    def test_without_the_tab_it_is_only_shown(self) -> None:
        out = attention.discuss(self.home, self.queue, "shop.pricing-page", self.herdr, self.spool)
        self.assertEqual(out["show"], "t3")
        self.assertNotIn("terminal.park", [c for c, _ in self.herdr.calls])

    def test_the_cli_passes_the_pane(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.home)}), \
                mock.patch.object(cli, "hub_parts", return_value=(self.herdr, self.spool)), \
                mock.patch.object(attention, "MOVE_WAIT", 0.0), mock.patch("time.sleep"):
            self.assertEqual(cli.main(["discuss", "shop.pricing-page", "--into", ":".join(self.into),
                                       "--below", "p-att"]), 0)
        self.assertEqual(json.loads(out.getvalue())["moved"], "t3")
        self.assertIn(("pane.focus", {"pane": "p-att"}), self.herdr.calls)


class Listing(AttentionBase):
    """Every view lists every item, whatever space it is in; each initiative comes with its space."""

    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t3")                                                 # shop
        self.raise_as("t5", opened_by="", key="draft")                     # blog
        self.hub(self.home, "t1").call("raise", item(key="budget"))         # the manager's

    def listed(self, *args: str) -> dict:
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.home)}):
            self.assertEqual(cli.main(["list", "--json", *args]), 0)
        return json.loads(out.getvalue())

    def test_every_item_always(self) -> None:
        out = self.listed()
        self.assertEqual(sorted(i.get("initiative", "") for i in out["items"]), ["", "blog", "shop"])
        self.assertNotIn("scope", out)

    def test_an_older_panel_s_space_is_ignored(self) -> None:
        self.assertEqual(len(self.listed("--space", "shop", "--all")["items"]), 3)

    def test_the_space_is_cos_s(self) -> None:
        (self.shop / "initiative.toml").write_text(
            'space = "Shop HQ"\n' + (self.shop / "initiative.toml").read_text(), encoding="utf-8")
        self.assertEqual(self.listed()["spaces"]["shop"], "Shop HQ")
        self.assertEqual(attention.spaces_of(self.home)["blog"], "blog")


class Decisions(AttentionBase):
    """An initiative manager's decision in its outbox is also an item, made once."""

    def source(self):
        spec = importlib.util.spec_from_file_location("attention_decisions", ROOT / "core" / "sources" /
                                                      "attention_decisions.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        src = mod.AttentionDecisions()
        src.name, src.home = "attention_decisions", self.home
        return src

    def baselined(self):
        """A source past its first poll, and its memory: the first poll only records what is there."""
        src, memory = self.source(), {}
        src.poll(memory)
        return src, memory

    def entry(self, kind: str, title: str) -> Path:
        path = instance.write_entry(self.shop / "outbox", kind, "shop", title, "Option A or B? I recommend A.")
        os.utime(path, (time_now() - 60, time_now() - 60))
        return path

    def test_a_decision_becomes_an_item_once(self) -> None:
        src, memory = self.baselined()
        path = self.entry("decision", "Which payment provider?")
        self.entry("report", "Shipped the checkout")
        self.assertEqual(src.poll(memory), [])
        found = attention.items(self.queue)
        self.assertEqual(len(found), 1)
        it = found[0]
        self.assertEqual((it["kind"], it["initiative"], it["role"], it["file"]),
                         ("decision", "shop", "initiative-manager", str(path)))
        self.assertTrue(it["id"].startswith("shop.decision-"))
        src.poll(memory)
        self.assertEqual(len(attention.items(self.queue)), 1)
        self.respond(it["id"], {"note": "A."})
        src.poll({})                                # even a lost memory doesn't make it again
        self.assertEqual(attention.items(self.queue), [])
        self.assertEqual([m["kind"] for m in self.messages("t2")], ["answer"])     # to its initiative manager

    def test_the_about_is_the_entry_s_first_paragraph_and_the_text_shows_once(self) -> None:
        src, memory = self.baselined()
        path = instance.write_entry(self.shop / "outbox", "decision", "shop", "Which provider?",
                                    "Stripe costs less; Adyen has the local methods.\n- A: Stripe\n- B: Adyen\n")
        os.utime(path, (time_now() - 60, time_now() - 60))
        src.poll(memory)
        [it] = attention.items(self.queue)
        self.assertEqual(it["about"], "Stripe costs less; Adyen has the local methods.")
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"MANAGER_HOME": str(self.home)}):
            cli.main(["--queue", str(self.queue), "show", it["id"], "--json"])
        shown = json.loads(out.getvalue())
        self.assertFalse(shown["body"].startswith("---"))
        self.assertEqual((shown["preview"]["same_as_body"], shown["preview"]["text"]), (True, ""))
        self.assertEqual(shown["preview"]["path"], str(path))                 # its "open" link stays

    def test_an_entry_that_starts_with_a_list_keeps_the_plain_about(self) -> None:
        src, memory = self.baselined()
        path = instance.write_entry(self.shop / "outbox", "decision", "shop", "Which?", "- A\n- B\n")
        os.utime(path, (time_now() - 60, time_now() - 60))
        src.poll(memory)
        self.assertEqual(attention.items(self.queue)[0]["about"], "shop's initiative manager asks for a decision.")

    def test_what_is_there_at_the_first_poll_is_not_news(self) -> None:
        """A decision from before this source ran may be settled long since: the first poll only
        remembers it, old or recent, and a lost memory does the same again."""
        old = self.entry("decision", "Old question")
        os.utime(old, (OLD, OLD))
        self.entry("decision", "Settled yesterday")
        src, memory = self.source(), {}
        self.assertEqual(src.poll(memory), [])
        src.poll(memory)
        self.source().poll({})
        self.assertEqual(attention.items(self.queue), [])
        self.entry("decision", "New question")
        src.poll(memory)
        self.assertEqual([it["title"] for it in attention.items(self.queue)], ["New question"])


def time_now() -> float:
    import time
    return time.time()


class Files(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.queue = self.root / "attention"

    def test_an_unreadable_item_is_listed_with_why(self) -> None:
        self.queue.mkdir()
        (self.queue / "shop.broken.md").write_text("no front matter\n")
        [it] = attention.items(self.queue)
        self.assertIn("no front matter", it["error"])

    def test_no_queue_yet_is_empty(self) -> None:
        self.assertEqual(attention.items(self.queue), [])

    def test_the_header_is_one_json_value_per_line(self) -> None:
        attention.raise_item(self.queue, item(), {"initiative": "acme", "role": "agent"},
                             now=datetime.datetime(2030, 3, 10, 14, 5))
        text = (self.queue / "acme.pricing-page.md").read_text()
        self.assertIn('options: ["Ship it", "Wait a week"]\n', text)
        self.assertIn('created: "2030-03-10T14:05:00"\n', text)

    def test_a_markdown_file_s_front_matter_is_not_shown(self) -> None:
        md = self.root / "entry.md"
        md.write_text("---\nkind: decision\ninitiative: shop\ntitle: Which?\n---\nThe question.\n")
        self.assertEqual(attention.preview(str(md))["text"], "The question.\n")
        self.assertEqual(attention.strip_front_matter("Text\n---\nmore\n---\n"), "Text\n---\nmore\n---\n")

    def test_first_paragraph(self) -> None:
        self.assertEqual(attention.first_paragraph("## Why\n\nOne line\nand two.\n\nNext."), "One line and two.")
        self.assertEqual(attention.first_paragraph("- a list\n"), "")
        self.assertTrue(attention.first_paragraph("word " * 300).endswith(" …"))

    def test_preview_by_type(self) -> None:
        md, log, code, html = (self.root / n for n in ("a.md", "run.log", "x.py", "p.html"))
        md.write_text("# Hi\n")
        log.write_text("start\nok\nERROR: disk full\nTraceback (most recent call last):\nend\n")
        code.write_text("print(1)\n")
        html.write_text("<b>hi</b>\n")
        self.assertEqual(attention.preview(str(md))["type"], "markdown")
        p = attention.preview(str(log))
        self.assertEqual((p["type"], p["marks"]), ("log", [2, 3]))
        self.assertEqual((attention.preview(str(code))["type"], attention.preview(str(code))["language"]),
                         ("code", "python"))
        self.assertEqual(attention.preview(str(html))["type"], "html")
        self.assertEqual(attention.preview(str(self.root / "gone.md"))["type"], "missing")


class Cli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.queue = Path(self.tmp.name) / "q"

    def run_cli(self, *args: str, stdin: str = "") -> tuple:
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("sys.stdin", io.StringIO(stdin)):
            rc = cli.main(["--queue", str(self.queue), *args])
        return rc, out.getvalue()

    def test_raise_list_and_show(self) -> None:
        rc, out = self.run_cli("raise", stdin=json.dumps({**item(), "initiative": "acme"}))
        self.assertEqual((rc, json.loads(out)), (0, {"id": "acme.pricing-page", "new": True}))
        rc, out = self.run_cli("list", "--json")
        self.assertEqual([i["id"] for i in json.loads(out)["items"]], ["acme.pricing-page"])
        rc, out = self.run_cli("show", "acme.pricing-page", "--json")
        shown = json.loads(out)
        self.assertEqual((shown["body"], shown["preview"]), ("## Details\n\nThe numbers.", {}))

    def test_an_ordinary_approval_accepts_a_pi_permission_key(self) -> None:
        rc, out = self.run_cli("raise", stdin=json.dumps(item(key="pi-permission-review", initiative="manager")))
        self.assertEqual((rc, json.loads(out)), (0, {"id": "manager.pi-permission-review", "new": True}))

    def test_list_is_in_the_sidebars_order(self) -> None:
        # The group with the newest item first, newest first within it: the order the panel goes
        # through, and moves on in when the item it shows is answered.
        self.queue.mkdir()
        for id, initiative, role, updated in [("acme.old", "acme", "agent", "2030-12-14T09:00:00"),
                                              ("blog.mid", "blog", "agent", "2030-12-14T10:00:00"),
                                              ("manager.plan", "", "manager", "2030-12-14T10:30:00"),
                                              ("acme.new", "acme", "agent", "2030-12-14T11:00:00"),
                                              ("other.loose", "", "other", "2030-12-14T08:00:00")]:
            fields = {"key": id.split(".")[1], "title": id, "kind": "review", "status": "open",
                      "initiative": initiative, "role": role, "created": updated, "updated": updated}
            attention.write(self.queue / f"{id}.md", fields, "")
        rc, out = self.run_cli("list", "--json")
        self.assertEqual([i["id"] for i in json.loads(out)["items"]],
                         ["acme.new", "acme.old", "manager.plan", "blog.mid", "other.loose"])
        rc, out = self.run_cli("list")
        self.assertEqual([line.split()[0] for line in out.splitlines()],
                         ["acme.new", "acme.old", "manager.plan", "blog.mid", "other.loose"])

    def test_show_makes_bare_addresses_links(self) -> None:
        self.run_cli("raise", stdin=json.dumps({**item(), "initiative": "acme",
                                                "about": "The PR: https://example.com/ann/shop/pull/12.",
                                                "body": "Notes: https://example.com/notes\n\n`https://example.com/code`"}))
        shown = json.loads(self.run_cli("show", "acme.pricing-page", "--json")[1])
        self.assertEqual(shown["about"], "The PR: <https://example.com/ann/shop/pull/12>.")
        self.assertEqual(shown["body"], "Notes: <https://example.com/notes>\n\n`https://example.com/code`")
        self.assertEqual(shown["decide"], item()["decide"])

    def test_linkify(self) -> None:
        for text, want in [
            ("See https://example.com/pull/12.", "See <https://example.com/pull/12>."),
            ("(https://example.com/a), and", "(<https://example.com/a>), and"),
            ("https://example.com/wiki/Foo_(bar)!", "<https://example.com/wiki/Foo_(bar)>!"),
            ("**https://example.com/k**", "**<https://example.com/k>**"),
            ("- https://example.com/a?x=1&y=2#z\n", "- <https://example.com/a?x=1&y=2#z>\n"),
        ]:
            self.assertEqual(cli.linkify(text), want)
        for kept in ["[pr](https://example.com/b)", "<https://example.com/c>", "![i](https://example.com/i.png)",
                     "`curl https://example.com/d`", "```\nhttps://example.com/e\n```\n",
                     '<a href="https://example.com/g">g</a>', "[see https://example.com/h](https://example.com/i)",
                     "x=https://example.com/m", "http://.", "/home/ann/notes.md", ""]:
            self.assertEqual(cli.linkify(kept), kept)

    def test_a_refusal_is_json_with_the_reason(self) -> None:
        rc, out = self.run_cli("raise", stdin=json.dumps(item(kind="nope")))
        self.assertEqual(rc, 1)
        self.assertIn("kind must be one of", json.loads(out)["error"])
        rc, out = self.run_cli("show", "acme.missing", "--json")
        self.assertIn("no open item", json.loads(out)["error"])

    def test_install_mod_links_and_leaves_others_alone(self) -> None:
        mods = Path(self.tmp.name) / "herdr" / "mods"
        mods.mkdir(parents=True)
        target = mods / "attention"
        self.assertIn("linked", cli.install_mod(target))
        self.assertEqual(Path(os.readlink(target)), cli.MOD)
        self.assertIn("already", cli.install_mod(target))
        target.unlink()
        target.symlink_to("/elsewhere/clone/core/herdr/attention")           # another clone's: repointed
        self.assertIn("linked", cli.install_mod(target))
        target.unlink()
        target.symlink_to("/elsewhere/something")
        with self.assertRaises(SystemExit):
            cli.install_mod(target)
        target.unlink()
        target.mkdir()
        with self.assertRaises(SystemExit):
            cli.install_mod(target)


MAIN = {"id": "root", "type": "row", "children": [
    {"id": "sidebar", "type": "column", "size": {"px": 268}, "children": [
        {"id": "sidebar-top", "type": "block", "size": {"px": 46}, "content": {"mod": "sheet-side", "props": {"part": "top"}}},
        {"id": "sidebar-lists", "type": "column", "children": [
            {"id": "spaces", "type": "block", "size": {"weight": 1}, "content": {"mod": "sheet-side", "props": {"part": "spaces"}}},
            {"id": "agents", "type": "block", "size": {"weight": 1}, "content": {"mod": "sheet-side", "props": {"part": "agents"}}}]},
        {"id": "sidebar-footer", "type": "block", "size": {"px": 32}, "content": {"mod": "sheet-side", "props": {"part": "foot"}}}]},
    {"id": "work", "type": "column", "children": [
        {"id": "tabs", "type": "block", "size": {"px": 46}, "window_drag": True, "content": {"mod": "sheet-tabs"}},
        {"id": "work-body", "type": "row", "children": [
            {"id": "sheet", "type": "row", "children": [
                {"id": "main", "type": "block", "content": {"tab": "active"}},
                {"id": "panel", "type": "column", "hidden": True, "children": [
                    {"id": "panel-body", "type": "stack", "active": "files", "children": []}]}]}]}]}]}


# What #26 put right of `panel`, and install-layout now takes out.
FIRST_COLUMN = {"id": "attention-panel", "type": "column", "size": {"px": 340}, "min": 260, "max": 640,
                "padding": [1, 0], "children": [
                    {"id": "attention", "type": "block", "content": {"mod": "attention", "props": {"part": "panel"}}}]}


def with_button(tree: dict) -> dict:
    """What the release before this one made of `main`: the tab bar in a row with the button."""
    tabs, work = cli.find_node(tree, "tabs")
    row = {"id": "attention-tab-row", "type": "row", "size": tabs["size"], "resizable": False,
           "children": [{k: v for k, v in tabs.items() if k != "size"},
                        {"id": "attention-button", "type": "block", "size": {"px": 132}, "window_drag": True,
                         "content": {"mod": "attention", "props": {"part": "button"}}}]}
    work["children"][work["children"].index(tabs)] = row
    tree["title"] = "Herdr + Attention"
    return tree


class InstallLayout(unittest.TestCase):
    """core/bin/attention.py install-layout, in a Herdr home of its own."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.herdr = Path(self.tmp.name) / "herdr-app"
        self.layouts = self.herdr / "layouts"
        self.layouts.mkdir(parents=True)
        (self.layouts / "main.json").write_text(json.dumps(MAIN), encoding="utf-8")
        (self.layouts / "mine.json").write_text('{"id": "root", "type": "row", "children": []}', encoding="utf-8")
        (self.herdr / "shared.json").write_text('{"layout": "mine"}', encoding="utf-8")
        self.before = {p.name: p.read_bytes() for p in self.layouts.iterdir()}
        self.calls = []

    def others_untouched(self) -> None:
        self.assertEqual({n: (self.layouts / n).read_bytes() for n in self.before}, self.before)

    def layout(self) -> dict:
        return json.loads((self.layouts / "attention.json").read_text(encoding="utf-8"))

    def fake_do(self, command, args):
        """Herdr's layout.clone: the file, copied, and the clone shown."""
        self.calls.append((command, args))
        if command == "layout.clone":
            (self.layouts / f"{args['as']}.json").write_bytes((self.layouts / f"{args['name']}.json").read_bytes())
        return {"ok": True}

    def assert_this_release(self, tree: dict) -> None:
        """The Manager block, the Initiatives and the section, those two alike, no Agents list; no
        button, no column; the tab bar where main has it."""
        section, lists = cli.find_node(tree, "attention-section")
        self.assertEqual(lists["id"], "sidebar-lists")
        self.assertEqual([c["id"] for c in lists["children"]],
                         ["manager-block", "spaces", "specialists-section", "attention-section"])
        self.assertEqual([c["size"] for c in lists["children"]],
                         [{"px": 66}, {"weight": 1}, {"px": 30}, {"weight": 1}])
        self.assertEqual(section["content"], {"mod": "attention", "props": {"part": "sidebar"}})
        self.assert_the_sidebar(tree)
        for gone in ("attention-button", "attention-tab-row", "attention-panel"):
            self.assertEqual(cli.find_node(tree, gone), (None, None))
        self.assert_the_chip(tree)
        self.assertEqual([c["id"] for c in cli.find_node(tree, "panel")[1]["children"]], ["main", "panel"])

    def assert_the_sidebar(self, tree: dict) -> None:
        """The manager apart over the Initiatives list, and no Agents list."""
        self.assertEqual(cli.find_node(tree, "spaces")[0]["content"], {"mod": "initiatives"})
        self.assertEqual(cli.find_node(tree, "manager-block")[0]["content"],
                         {"mod": "manager-chip", "props": {"part": "sidebar"}})
        self.assertEqual(cli.find_node(tree, "agents"), (None, None))

    def assert_the_chip(self, tree: dict) -> None:
        """The tab bar and the manager chip in a row, in the bar's place and height in main."""
        tabs, work = cli.find_node(json.loads(json.dumps(MAIN)), "tabs")
        bar, row = cli.find_node(tree, "tabs")
        self.assertEqual(row["id"], "manager-chip-row")
        self.assertEqual((row["size"], row["resizable"]), (tabs["size"], False))
        self.assertEqual(cli.find_node(tree, "manager-chip-row")[1]["id"], work["id"])
        self.assertEqual(bar, {**{k: v for k, v in tabs.items() if k != "size"}, "size": {"weight": 1}})
        chip = row["children"][1]
        self.assertEqual((chip["id"], chip["content"]), ("manager-chip", {"mod": "manager-chip"}))
        self.assertEqual(len(row["children"]), 2)

    def test_main_is_copied_once_with_the_section(self) -> None:
        self.assertIn("made", cli.install_layout(self.herdr))
        self.assert_this_release(self.layout())
        self.others_untouched()
        made = (self.layouts / "attention.json").read_bytes()
        self.assertIn("already", cli.install_layout(self.herdr))           # again: nothing changes
        self.assertEqual((self.layouts / "attention.json").read_bytes(), made)
        self.others_untouched()

    def test_with_herdr_running_it_clones_and_shows_what_was_shown(self) -> None:
        cli.install_layout(self.herdr, do=self.fake_do)
        self.assertEqual(self.calls, [("layout.clone", {"name": "main", "as": "attention"}),
                                      ("layout.switch", {"name": "mine"})])
        self.assert_this_release(self.layout())
        self.others_untouched()
        self.calls.clear()
        cli.install_layout(self.herdr, do=self.fake_do, switch=True)
        self.assertEqual(self.calls, [("layout.switch", {"name": "attention"})])

    def earlier(self, column: bool) -> dict:
        """The `attention` layout the previous release made (the button), with the first release's
        column too when `column`, and a look the owner gave it since."""
        tree = with_button(json.loads(json.dumps(MAIN)))
        tree["theme"] = "owner's pick"
        if column:
            cli.find_node(tree, "panel")[1]["children"].append(dict(FIRST_COLUMN))
        (self.layouts / "attention.json").write_text(json.dumps(tree, indent=2), encoding="utf-8")
        self.before = {p.name: p.read_bytes() for p in self.layouts.iterdir() if p.name != "attention.json"}
        return tree

    def test_the_button_goes_and_the_section_comes_the_rest_kept(self) -> None:
        self.earlier(column=False)
        said = cli.install_layout(self.herdr, do=self.fake_do)
        self.assertIn("removed the Attention button", said)
        self.assertIn("added the Attention section", said)
        self.assertIn("added the manager chip to the top bar", said)
        self.assertEqual(self.calls, [])                    # an edit of the file: Herdr follows it
        tree = self.layout()
        self.assert_this_release(tree)
        self.assertEqual(tree["theme"], "owner's pick")
        self.others_untouched()
        made = (self.layouts / "attention.json").read_bytes()
        self.assertIn("already", cli.install_layout(self.herdr, do=self.fake_do))      # again: nothing changes
        self.assertEqual((self.layouts / "attention.json").read_bytes(), made)
        self.others_untouched()

    def test_a_layout_with_the_section_gains_the_chip_once(self) -> None:
        tree = json.loads(json.dumps(MAIN))
        cli.add_section(tree)
        (self.layouts / "attention.json").write_text(json.dumps(tree), encoding="utf-8")
        self.assertTrue(cli.install_layout(self.herdr).startswith("added the manager chip to the top bar; "))
        self.assert_this_release(self.layout())
        made = (self.layouts / "attention.json").read_bytes()
        self.assertIn("already", cli.install_layout(self.herdr))
        self.assertEqual((self.layouts / "attention.json").read_bytes(), made)

    def test_the_previous_release_s_sidebar_gets_the_manager_and_initiatives_once(self) -> None:
        """Section and chip there, the Agents list too, the owner's own heights: the Manager block in,
        the Initiatives list drawing the spaces block, the Agents list out, the rest as it was."""
        tree = json.loads(json.dumps(MAIN))
        cli.add_section(tree)
        cli.manager_chip.add(tree)
        lists = cli.find_node(tree, "sidebar-lists")[0]
        for child, weight in zip(lists["children"], (0.65, 1.33, 1.01)):
            child["size"] = {"weight": weight}
        tree["theme"] = "owner's pick"
        (self.layouts / "attention.json").write_text(json.dumps(tree), encoding="utf-8")
        said = cli.install_layout(self.herdr)
        self.assertEqual(said.split(" in ")[0], "put the Manager block at the top of the sidebar; named the spaces "
                         "list Initiatives, without the manager's space; added the Specialists section under the "
                         "Initiatives; took the Agents list out of the sidebar")
        tree = self.layout()
        self.assert_the_sidebar(tree)
        self.assert_the_chip(tree)
        lists = cli.find_node(tree, "sidebar-lists")[0]
        self.assertEqual([(c["id"], c["size"]) for c in lists["children"]],
                         [("manager-block", {"px": 66}), ("spaces", {"weight": 0.65}),
                          ("specialists-section", {"px": 30}), ("attention-section", {"weight": 1.33})])
        self.assertEqual(tree["theme"], "owner's pick")
        made = (self.layouts / "attention.json").read_bytes()
        self.assertIn("already", cli.install_layout(self.herdr))
        self.assertEqual((self.layouts / "attention.json").read_bytes(), made)
        self.others_untouched()

    def test_a_sidebar_without_a_spaces_block_is_left_as_it_is(self) -> None:
        tree = {"id": "root", "type": "row", "children": [{"id": "agents", "type": "block"}]}
        self.assertFalse(cli.sidebar.add_manager(tree))
        self.assertFalse(cli.sidebar.initiatives(tree))
        self.assertTrue(cli.sidebar.drop_agents(tree))
        self.assertEqual(tree, {"id": "root", "type": "row", "children": []})

    def test_a_layout_without_a_tab_bar_gets_no_chip(self) -> None:
        tree = {"id": "root", "type": "row", "children": []}
        self.assertFalse(cli.manager_chip.add(tree))
        self.assertEqual(tree, {"id": "root", "type": "row", "children": []})

    def test_the_first_release_s_column_goes_too(self) -> None:
        self.earlier(column=True)
        said = cli.install_layout(self.herdr)
        self.assertIn("removed the Attention column", said)
        self.assert_this_release(self.layout())

    def test_the_column_alone_is_still_ours(self) -> None:
        tree = json.loads(json.dumps(MAIN))
        cli.find_node(tree, "panel")[1]["children"].append(dict(FIRST_COLUMN))
        (self.layouts / "attention.json").write_text(json.dumps(tree), encoding="utf-8")
        self.assertIn("removed", cli.install_layout(self.herdr))
        self.assert_this_release(self.layout())

    def test_the_cli_migrates_too(self) -> None:
        self.earlier(column=True)
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(self.herdr)}), \
                mock.patch.object(cli, "running", return_value=False):
            self.assertEqual(cli.main(["install-layout"]), 0)
        self.assertIn("removed", out.getvalue())
        self.assert_this_release(self.layout())
        self.others_untouched()

    def test_a_layout_of_that_name_without_attention_is_left_alone(self) -> None:
        (self.layouts / "attention.json").write_text('{"id": "root", "type": "row", "children": []}', encoding="utf-8")
        with self.assertRaises(SystemExit):
            cli.install_layout(self.herdr)
        self.assertEqual(json.loads((self.layouts / "attention.json").read_text())["children"], [])

    def test_a_main_of_another_shape_changes_nothing(self) -> None:
        (self.layouts / "main.json").write_text('{"id": "root", "type": "row", "children": []}', encoding="utf-8")
        with self.assertRaises(ValueError):
            cli.install_layout(self.herdr, do=self.fake_do)
        self.assertEqual(self.calls, [])                                   # checked before cloning
        self.assertFalse((self.layouts / "attention.json").exists())

    def test_an_earlier_layout_without_the_spaces_list_is_not_written(self) -> None:
        tree = self.earlier(column=False)
        lists = cli.find_node(tree, "sidebar-lists")[0]
        lists["children"] = [c for c in lists["children"] if c["id"] != "spaces"]
        (self.layouts / "attention.json").write_text(json.dumps(tree), encoding="utf-8")
        before = (self.layouts / "attention.json").read_bytes()
        with self.assertRaises(ValueError):
            cli.install_layout(self.herdr)
        self.assertEqual((self.layouts / "attention.json").read_bytes(), before)

    def test_the_cli_reads_herdr_app_home(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"HERDR_APP_HOME": str(self.herdr)}), \
                mock.patch.object(cli, "running", return_value=False):
            self.assertEqual(cli.main(["install-layout"]), 0)
        self.assertIn("made", out.getvalue())
        self.assertTrue((self.layouts / "attention.json").is_file())

    def test_tab_ids(self) -> None:
        self.assertEqual(cli.tab_ids("sp1:tb2"), ("sp1", "tb2"))
        with self.assertRaises(ValueError):
            cli.tab_ids("sp1")


def cli_run(*args: str, env: Optional[dict] = None) -> tuple:
    out = io.StringIO()
    with redirect_stdout(out), mock.patch.dict(os.environ, env or {}):
        rc = cli.main(list(args))
    return rc, out.getvalue()


class Agreement(unittest.TestCase):
    """The mod and the CLI say which release they are; a checkout is never read as the owner's list."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()

    def test_the_mod_and_the_cli_are_raised_together(self) -> None:
        self.assertEqual(attention.mod_protocol(cli.MOD), attention.PROTOCOL)
        rc, out = cli_run("version", "--json", env={"MANAGER_HOME": str(self.home)})
        self.assertEqual((rc, json.loads(out)["protocol"], json.loads(out)["home"]), (0, attention.PROTOCOL, str(self.home)))

    def test_a_mod_without_a_protocol_is_the_first_release(self) -> None:
        (self.home / "main.js").write_text("const REFRESH_MS = 30000;\n", encoding="utf-8")
        self.assertIsNone(attention.mod_protocol(self.home))
        self.assertIsNone(attention.mod_protocol(self.home / "gone"))

    def test_a_home_without_manager_toml_is_refused_not_empty(self) -> None:
        rc, out = cli_run("list", "--json", env={"MANAGER_HOME": str(self.home)})
        self.assertEqual(rc, 1)
        self.assertIn("not a manager's home (no manager.toml)", json.loads(out)["error"])
        self.assertFalse((self.home / "attention").exists())
        (self.home / "manager.toml").write_text('[instance]\nkind = "manager"\n', encoding="utf-8")
        rc, out = cli_run("list", "--json", env={"MANAGER_HOME": str(self.home)})
        self.assertEqual((rc, json.loads(out)["items"]), (0, []))

    def test_an_initiative_manager_s_home_is_refused(self) -> None:
        (self.home / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.tmp.name}"\n', encoding="utf-8")
        rc, out = cli_run("list", "--json", env={"MANAGER_HOME": str(self.home)})
        self.assertIn("initiative manager's home", json.loads(out)["error"])

    def test_a_queue_given_is_read_anywhere(self) -> None:
        rc, out = cli_run("--queue", str(self.home / "q"), "list", "--json", env={"MANAGER_HOME": str(self.home)})
        self.assertEqual(rc, 0)

    def test_health_that_is_not_the_panel_s_reads_as_unknown(self) -> None:
        self.assertIsNone(attention.read_health(self.home))
        attention.health_path(self.home).parent.mkdir()
        attention.health_path(self.home).write_text("{nope", encoding="utf-8")
        self.assertEqual(attention.read_health(self.home)["state"], "unknown")
        attention.health_path(self.home).write_text('{"state": "ok", "since": 5}', encoding="utf-8")
        self.assertEqual(attention.read_health(self.home)["state"], "ok")


class ModLink(unittest.TestCase):
    """install-mod reloads the panel; install-mod --check says whether all is well."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.herdr = root / "herdr"
        (self.herdr / "mods").mkdir(parents=True)
        self.target = self.herdr / "mods" / "attention"
        self.home = root / "home"
        self.home.mkdir()
        (self.home / "manager.toml").write_text('[instance]\nkind = "manager"\n', encoding="utf-8")

    def test_install_mod_always_reloads(self) -> None:
        self.assertIn("reloaded", cli.install_mod(self.target))
        os.utime(self.target, (1, 1), follow_symlinks=False)
        self.assertIn("already; reloaded", cli.install_mod(self.target))
        self.assertGreater(self.target.lstat().st_mtime, 1000)
        self.assertEqual(cli.MOD.stat().st_mtime, cli.MOD.stat().st_mtime)    # the folder itself untouched

    def check(self):
        with mock.patch.object(cli, "MOD", self.home / "core" / "herdr" / "attention"):
            return cli.check_mod(self.home, self.herdr)

    def mod(self, folder: Path, protocol: Optional[int] = attention.PROTOCOL) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "main.js").write_text(f"const PROTOCOL = {protocol};\n" if protocol else "// old\n", encoding="utf-8")
        return folder

    def health(self, **fields) -> None:
        attention.health_path(self.home).parent.mkdir(exist_ok=True)
        attention.health_path(self.home).write_text(json.dumps(fields), encoding="utf-8")

    def test_all_well(self) -> None:
        self.target.symlink_to(self.mod(self.home / "core" / "herdr" / "attention"))
        self.health(state="ok", since=1, mod=attention.PROTOCOL, cli=attention.PROTOCOL)
        lines, good = self.check()
        self.assertTrue(good, lines)
        self.assertIn(f"home:     this home ({self.home})", lines)
        self.assertIn(f"versions: mod v{attention.PROTOCOL}, CLI v{attention.PROTOCOL}: agree", lines)
        self.assertTrue(lines[-1].startswith("panel:    ok since"))

    def test_another_checkout_a_gone_folder_and_no_link(self) -> None:
        self.target.symlink_to(self.mod(Path(self.tmp.name) / "work" / "core" / "herdr" / "attention"))
        lines, good = self.check()
        self.assertFalse(good)
        self.assertTrue(any(l.startswith("home:     another checkout") for l in lines), lines)
        self.target.unlink()
        self.target.symlink_to(Path(self.tmp.name) / "removed" / "core" / "herdr" / "attention")
        lines, good = self.check()
        self.assertTrue(any("doesn't exist" in l for l in lines), lines)
        self.target.unlink()
        lines, good = self.check()
        self.assertEqual((good, len(lines)), (False, 1))

    def test_versions_that_differ_and_a_panel_that_says_unknown(self) -> None:
        self.target.symlink_to(self.mod(self.home / "core" / "herdr" / "attention", protocol=None))
        self.health(state="unknown", since=1, reason="The panel and x differ (mod v2, CLI v1)")
        lines, good = self.check()
        self.assertFalse(good)
        self.assertIn(f"versions: mod v1, CLI v{attention.PROTOCOL}: differ", lines)
        self.assertIn("unknown since", lines[-1])

    def test_a_checkout_linked_to_itself_is_still_not_the_owner_s(self) -> None:
        (self.home / "manager.toml").unlink()
        self.target.symlink_to(self.mod(self.home / "core" / "herdr" / "attention"))
        lines, good = self.check()
        self.assertFalse(good)
        self.assertTrue(any("not a manager's home" in l for l in lines), lines)

    def test_the_cli_exits_1_when_not_well(self) -> None:
        rc, out = cli_run("install-mod", "--check", env={"MANAGER_HOME": str(self.home), "HERDR_APP_HOME": str(self.herdr)})
        self.assertEqual(rc, 1)
        self.assertIn("isn't there", out)


class Health(unittest.TestCase):
    """core/sources/attention_health.py: a panel stuck on "unknown", and a mod linked elsewhere."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.home, self.herdr = root / "home", root / "herdr"
        self.mine = self.home / "core" / "herdr" / "attention"
        self.mine.mkdir(parents=True)
        (self.herdr / "mods").mkdir(parents=True)
        (self.herdr / "mods" / "attention").symlink_to(self.mine)
        spec = importlib.util.spec_from_file_location("attention_health", ROOT / "core" / "sources" / "attention_health.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.src = mod.AttentionHealth()
        self.src.name, self.src.home, self.src.herdr = "attention_health", self.home, self.herdr
        self.t = 10_000.0
        self.src.now = lambda: self.t
        self.memory: dict = {}

    def health(self, state: str, since: float = 0, reason: str = "the queue can't be read. boom") -> None:
        attention.health_path(self.home).parent.mkdir(exist_ok=True)
        attention.health_path(self.home).write_text(json.dumps({"state": state, "since": since, "reason": reason}))

    def poll(self):
        return [(s.kind, s.level) for s in self.src.poll(self.memory)]

    def test_a_healthy_home_and_one_without_a_report_say_nothing(self) -> None:
        self.assertEqual(self.poll(), [])
        self.health("ok", since=1)
        self.assertEqual(self.poll(), [])

    def test_unknown_for_two_minutes_is_one_line_per_episode_then_recovery(self) -> None:
        self.health("unknown", since=self.t - 30)
        self.assertEqual(self.poll(), [])                                  # a slow first read is not down
        self.t += 100
        [line] = self.src.poll(self.memory)
        self.assertEqual((line.kind, line.level), ("attention_down", "important"))
        self.assertIn("boom", line.text)
        self.assertIn("install-mod --check", line.action)
        self.t += 600
        self.assertEqual(self.poll(), [])                                  # once per episode
        self.health("ok", since=self.t)
        self.assertEqual(self.poll(), [("attention_up", "info")])
        self.assertEqual(self.poll(), [])
        self.health("unknown", since=self.t - 300)                         # a new episode
        self.assertEqual(self.poll(), [("attention_down", "important")])

    def test_a_version_mismatch_says_pull_and_reload(self) -> None:
        self.health("unknown", since=1, reason="The panel and /x differ (mod v2, CLI v1): pull /x, then reload the mod")
        [line] = self.src.poll(self.memory)
        self.assertIn("git pull", line.action)
        self.assertIn("install-mod", line.action)

    def test_a_report_without_a_time_counts_from_when_it_was_seen(self) -> None:
        attention.health_path(self.home).parent.mkdir()
        attention.health_path(self.home).write_text("not json")
        self.assertEqual(self.poll(), [])
        self.t += GRACE_S
        self.assertEqual(self.poll(), [("attention_down", "important")])

    def test_a_mod_linked_elsewhere_once_per_target(self) -> None:
        link = self.herdr / "mods" / "attention"
        link.unlink()
        work = Path(self.tmp.name) / "work" / "core" / "herdr" / "attention"
        work.mkdir(parents=True)
        link.symlink_to(work)
        [line] = self.src.poll(self.memory)
        self.assertEqual((line.kind, line.level), ("attention_mod_link", "info"))
        self.assertIn("outside this home", line.text)
        self.assertEqual(self.poll(), [])
        link.unlink()
        link.symlink_to(Path(self.tmp.name) / "removed" / "core" / "herdr" / "attention")
        [line] = self.src.poll(self.memory)
        self.assertIn("doesn't exist", line.text)
        link.unlink()
        link.symlink_to(self.mine)
        self.assertEqual(self.poll(), [])                                  # fixed: quiet
        link.unlink()
        link.symlink_to(work)
        self.assertEqual(self.poll(), [("attention_mod_link", "info")])   # again: told again

    def test_no_herdr_says_nothing(self) -> None:
        (self.herdr / "mods" / "attention").unlink()
        self.assertEqual(self.poll(), [])

    def test_an_initiative_manager_s_home_does_nothing(self) -> None:
        (self.home / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.tmp.name}"\n', encoding="utf-8")
        self.health("unknown", since=1)
        self.assertEqual(self.poll(), [])

    def test_it_is_a_default_source(self) -> None:
        from watch import load_sources
        self.assertIn("attention_health", [s.name for s in load_sources(ROOT / "core" / "sources")])


GRACE_S = 120


if __name__ == "__main__":
    unittest.main()


class Assistant(SplitBase):
    """Discuss when nobody that raised the item can be reached: an assistant in its initiative, briefed
    from core/templates/attention-assistant.md, below the item; resumed by the next Discuss."""

    def setUp(self) -> None:
        super().setUp()
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": ""}):
            self.raise_as("t3")                                   # raised again, without a session id
        self.herdr.dead.add(self.tab_id("review"))                # and its agent has ended

    def opened(self):
        return [a for c, a in self.herdr.calls if c == "terminal.open"]

    def mcp_args(self, argv):
        cfg = json.loads(next(a for a in argv if a.startswith("--mcp-config="))[len("--mcp-config="):])
        return cfg["mcpServers"]["cos"]["args"]

    def test_an_assistant_starts_in_the_initiative_below_the_item(self) -> None:
        out = self.discuss()
        self.assertEqual((out["assistant"], out["initiative"]), ("new", "shop"))
        (args,) = self.opened()
        self.assertEqual((args["folder"], args["place"]), (str(self.folder), "down"))     # shop's folder
        argv = args["argv"]
        session = argv[argv.index("--session-id") + 1]
        self.assertEqual(argv[:4], ["sh", "-l", "--session-id", session])                 # shop's launcher
        self.assertEqual(argv[-2:], [hub.CHANNELS, f"Read {out['brief']} and follow it."])
        cos = self.mcp_args(argv)
        self.assertEqual(cos[cos.index("--home") + 1], str(self.home))
        self.assertIn("--agent", cos)
        self.assertEqual(cos[-2:], ["--initiative", "shop"])                              # its place won't say
        self.assertNotIn("--opened-by", cos)
        address = out["opened"]
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", [address]))
        self.assertEqual(self.herdr.labels[address][attention.RESUMED], "tb-desk")       # ends with it
        self.assertEqual(self.herdr.labels[address][attention.ASSISTANT_LABEL], "shop.pricing-page")
        item, _ = attention.load(self.queue, "shop.pricing-page")
        self.assertEqual((item["assistant"], item["assistant_session"], item["assistant_brief"]),
                         (address, session, out["brief"]))
        self.assertEqual(item["raised_by"], "t3")

    def test_the_launcher_s_env_goes_first(self) -> None:
        toml = self.shop / "initiative.toml"
        toml.write_text(toml.read_text().replace('launcher = "sh -l"', 'launcher = "sh -l"\nenv = { SHOP_ENV = "local" }'))
        argv = self.opened()[0]["argv"] if self.discuss() else None
        self.assertEqual(argv[:4], ["env", "SHOP_ENV=local", "sh", "-l"])

    def test_the_brief_holds_the_item_and_the_limits(self) -> None:
        brief = Path(self.discuss()["brief"])
        self.assertEqual(brief, self.shop / "briefs" / "attention-pricing-page.md")
        text = brief.read_text()
        self.assertNotIn("{{", text)
        item_path = str(self.queue / "shop.pricing-page.md")
        for want in ("in shop", "id `shop.pricing-page`, key `pricing-page`", item_path, "## Details",
                     "The numbers.", 'title: "Pricing page: ship the new tiers?"', str(self.folder),
                     "the same key, `pricing-page`", "shop's initiative manager, which relays it to t3",
                     "Merge, deploy", "the charter"):
            self.assertIn(want, text)

    def test_its_initiative_manager_hears_of_it_once(self) -> None:
        out = self.discuss()
        self.assertEqual(out["told"], "t2")
        (msg,) = self.messages("t2")
        self.assertEqual((msg["from"], msg["kind"]), ("owner", "fyi"))
        self.assertIn(out["opened"], msg["body"])
        self.assertIn(out["brief"], msg["body"])
        self.back()
        self.discuss()                                                    # resumed: not news
        self.assertEqual(len(self.messages("t2")), 1)

    def test_the_next_discuss_resumes_it(self) -> None:
        first = self.discuss()
        session = first["argv"][first["argv"].index("--session-id") + 1]
        self.assertEqual(self.back(), [first["opened"]])                  # End closes it
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", []))
        again = self.discuss()
        self.assertEqual(again["assistant"], "resumed")
        argv = self.opened()[-1]["argv"]
        self.assertEqual(argv[:4], ["sh", "-l", "--resume", session])
        self.assertEqual(argv[-1], hub.CHANNELS)                          # no first message: it has its brief
        self.assertEqual(self.mcp_args(argv)[-2:], ["--initiative", "shop"])
        item, _ = attention.load(self.queue, "shop.pricing-page")
        self.assertEqual((item["assistant"], item["assistant_session"]), (again["opened"], session))

    def test_a_running_assistant_is_used_not_another(self) -> None:
        first = self.discuss()
        hub.register(self.herdr, first["opened"], hub.AGENT, channel=True, initiative="shop")
        again = self.discuss()
        self.assertEqual((again["here"], again["assistant"]), (first["opened"], "running"))
        self.assertEqual(len(self.opened()), 1)

    def test_its_raise_changes_the_item_and_keeps_the_raiser(self) -> None:
        out = self.discuss()
        address = out["opened"]
        session = out["argv"][out["argv"].index("--session-id") + 1]
        hub.register(self.herdr, address, hub.AGENT, channel=False, initiative="shop", session=session)
        h = cos_mcp.Hub.session(self.home, True, herdr=self.herdr, me=address, channel=False,
                                initiative="shop", spool=self.spool, sleep=self.clock.sleep, clock=self.clock)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": session}):
            said = h.call("raise", item(title="Pricing page: ship the new tiers on Monday?"))
        self.assertIn("updated shop.pricing-page", said)
        updated, _ = attention.load(self.queue, "shop.pricing-page")
        self.assertEqual(updated["title"], "Pricing page: ship the new tiers on Monday?")
        self.assertEqual((updated["raised_by"], updated["role"]), ("t3", hub.AGENT))     # still t3's
        self.assertEqual((updated["assistant"], updated["assistant_session"]), (address, session))
        self.assertIn("t2", [a.id for a in h.directory().visible_to(h.whoami(h.directory()))])   # may tell it

    def test_the_raiser_s_own_update_keeps_the_assistant(self) -> None:
        out = self.discuss()
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": ""}):
            self.raise_as("t3", title="Pricing: still?")
        updated, _ = attention.load(self.queue, "shop.pricing-page")
        self.assertEqual(updated["assistant"], out["opened"])

    def test_an_item_of_no_initiative_is_refused_with_what_to_do(self) -> None:
        attention.raise_item(self.queue, item(key="loose"), {"role": "other", "raised_by_desc": "a shell"})
        out = self.discuss("other.loose")
        self.assertIn("belongs to no initiative", out["error"])
        self.assertIn("answer it here", out["error"])
        self.assertEqual(self.opened(), [])

    def test_an_initiative_it_can_not_start_in_says_what_to_fix(self) -> None:
        attention.raise_item(self.queue, item(key="a"), {"role": "agent", "initiative": "acme"})
        self.assertIn("no initiative.toml", self.discuss("acme.a")["error"])
        (self.shop / "initiative.toml").write_text(f'folder = "{self.folder}"\n')
        self.assertIn("add `launcher`", self.discuss()["error"])
        (self.shop / "initiative.toml").write_text(f'folder = "{self.folder}"\nlauncher = "no-such-launcher-x"\n')
        self.assertIn("not on PATH", self.discuss()["error"])
        self.assertEqual(self.opened(), [])

    def test_a_decision_from_the_outbox_brings_its_initiative_manager(self) -> None:
        entry = self.shop / "outbox" / "2026-12-06-1200-pick-a-host.md"
        entry.parent.mkdir()
        entry.write_text("---\nkind: decision\n---\nWhich host?\n", encoding="utf-8")
        id = attention.from_decision(self.queue, entry, "shop", {"title": "Pick a host"})
        self.assertEqual(self.discuss(id)["moved"], "t2")                # it raised it: the live owner
        self.back()
        self.herdr.dead.add(self.tab_id("im"))
        self.assertEqual(self.discuss(id)["starting"], "shop")           # down: started light
        attention.clear_start(self.queue, "shop")
        (self.shop / "initiative.toml").write_text(f'folder = "{self.folder}"\nlauncher = "sh -l"\n[parts]\nweb = "npm start"\n')
        out = self.discuss(id)                                            # nothing to start it from
        self.assertEqual(out["assistant"], "new")
        self.assertIn("no manager part", out["why"])
        self.assertIn(f"from {entry}", Path(out["brief"]).read_text())


class HubInitiative(Base):
    """`--initiative`: an agent whose place doesn't say its initiative (an Attention assistant)."""

    def test_claude_args_pass_it_to_an_agent_only(self) -> None:
        cfg = lambda args: json.loads(args[0][len("--mcp-config="):])["mcpServers"]["cos"]["args"]
        self.assertEqual(cfg(hub.claude_args(self.home, opened_by="", initiative="shop"))[-2:], ["--initiative", "shop"])
        self.assertNotIn("--initiative", cfg(hub.claude_args(self.home)))

    def test_whoami_takes_it_without_herdr(self) -> None:
        h = cos_mcp.Hub.session(self.home, True, herdr=self.herdr, me="", initiative="shop", spool=self.spool)
        self.assertEqual(h.me_or_role().initiative, "shop")


class DiscussIm(SplitBase):
    """Discuss on an item shop's initiative manager raised (t2, in tab im): a live owner first. It
    runs under its id or a newer one: brought below; it is down: started light, then brought; never
    its old conversation resumed as a second initiative manager."""

    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t2", agent=False, opened_by="", key="launch", kind="question")
        self.wall = [1000.0]

    def discuss(self, id: str = "shop.launch", into=None, **kw):
        return super().discuss(id, into, wall=lambda: self.wall[0], **kw)

    def argvs(self):
        return [a.get("argv") or [] for c, a in self.herdr.calls if c in ("terminal.open", "tab.new", "space.new")]

    def restart_im(self, new: str = "t9") -> None:
        """t2 restarted: tab im runs a new session under another id."""
        self.term("shop", "im")["terminal"] = new
        self.herdr.labels[new] = self.herdr.labels.pop("t2")

    def resume_false(self, own_launcher: str = "") -> None:
        launcher = f', launcher = "{own_launcher}"' if own_launcher else ""
        (self.shop / "initiative.toml").write_text(
            f'folder = "{self.folder}"\nlauncher = "sh -l"\n[parts]\nmanager = {{ tab = "im", resume = false{launcher} }}\n')

    def test_a_restarted_initiative_manager_is_brought_not_resumed(self) -> None:
        self.restart_im()
        out = self.discuss()
        self.assertEqual(out["moved"], "t9")
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", ["t9"]))
        self.assertEqual(self.argvs(), [])
        msg = self.messages("t9")[-1]
        self.assertIn("id shop.launch, key launch", msg["body"])
        self.assertIn("You raised it in an earlier session", msg["body"])
        self.assertNotIn("started you light", msg["body"])
        self.back()                                                       # End: home, still running
        self.assertEqual(self.tabs("shop")[0], ("im", ["t9"]))

    def test_a_down_initiative_manager_is_started_light_then_brought(self) -> None:
        self.herdr.dead.add(self.tab_id("im"))
        out = self.discuss()
        self.assertEqual((out["starting"], out["services"]), ("shop", ""))
        self.assertEqual(self.spawned, ["shop"])
        self.assertEqual(self.discuss()["starting"], "shop")             # asked again: not started twice
        self.assertEqual(self.spawned, ["shop"])
        self.assertEqual(self.argvs(), [])                                # Discuss itself opened nothing

        state = attention.run_light(self.home, self.queue, "shop", self.herdr, self.clock.sleep, self.clock,
                                    wall=lambda: self.wall[0], poll=0.5)   # what the background process does
        self.assertEqual(state["rc"], 0, state["said"])
        self.assertEqual([t for t, _ in self.tabs("shop")], ["im", "review", "web"])   # tab 1; web not started
        (new,) = [x for x in next(t for t in self.herdr.spaces if t["name"] == "shop")["tabs"][0]["terminals"]]
        self.assertEqual(self.discuss()["starting"], "shop")             # its tab runs, Claude Code not yet
        new["app"] = "claude-code"
        out = self.discuss()
        self.assertEqual(out["moved"], new["terminal"])
        self.assertIn("Discuss started you light", self.messages(new["terminal"])[-1]["body"])
        self.assertFalse(attention.start_path(self.queue, "shop").exists())
        self.assertFalse(any("--resume" in a or any(x.startswith("--resume") for x in a) for a in self.argvs()))
        self.back()
        self.assertEqual(self.tabs("shop")[0], ("im", [new["terminal"]]))   # End: home, still running

    def test_with_resume_false_it_is_started_light_never_resumed(self) -> None:
        self.resume_false()
        self.herdr.dead.add(self.tab_id("im"))
        self.assertEqual(self.discuss()["starting"], "shop")
        attention.run_light(self.home, self.queue, "shop", self.herdr, self.clock.sleep, self.clock,
                            wall=lambda: self.wall[0], poll=0.5)
        self.assertTrue(self.argvs())
        for argv in self.argvs():
            self.assertFalse([a for a in argv if a.startswith("--resume")], argv)

    def test_the_services_are_said_when_they_build_the_space(self) -> None:
        (self.shop / "initiative.toml").write_text(
            f'folder = "{self.folder}"\nlauncher = "sh -l"\nspace = "shop-stack"\nspace_by = "services"\n'
            '[parts]\nmanager = { tab = "im" }\nservices = { run = "true", up = "true", wait = 30 }\n')
        self.herdr.dead.add(self.tab_id("im"))
        out = self.discuss()
        self.assertEqual((out["starting"], out["services"]), ("shop", "services"))
        self.wall[0] += attention.START_WAIT + 10                        # the stack's wait counts too
        self.assertEqual(self.discuss()["services"], "services")

    def test_one_that_can_not_start_gets_the_assistant_with_why(self) -> None:
        self.herdr.dead.add(self.tab_id("im"))
        self.discuss()
        attention.write_start(self.queue, "shop", {**attention.read_start(self.queue, "shop"), "rc": 1,
                                                    "said": "shop manager: tab im opened, but its program isn't running"})
        out = self.discuss()
        self.assertEqual(out["assistant"], "new")
        self.assertIn("couldn't be started (cos said: shop manager: tab im opened", out["why"])
        self.assertFalse(attention.start_path(self.queue, "shop").exists())

    def test_one_that_never_comes_up_gets_the_assistant(self) -> None:
        self.herdr.dead.add(self.tab_id("im"))
        self.discuss()
        self.wall[0] += attention.START_WAIT + 1
        out = self.discuss()
        self.assertEqual(out["assistant"], "new")
        self.assertIn("didn't come up within 120 s", out["why"])

    def test_a_failed_light_start_is_kept_for_discuss(self) -> None:
        self.herdr.dead.add(self.tab_id("im"))
        self.discuss()
        (self.shop / "initiative.toml").write_text('launcher = "no-such-launcher-x"\n[parts]\nmanager = {}\n')
        state = attention.run_light(self.home, self.queue, "shop", self.herdr, self.clock.sleep, self.clock,
                                    wall=lambda: self.wall[0])
        self.assertEqual(state["rc"], 1)
        self.assertIn("not on PATH", state["said"])
        self.assertEqual(attention.read_start(self.queue, "shop")["rc"], 1)


class NoResumeLaunchers(SplitBase):
    """resume = false (its launcher refuses --resume) is honoured: no argv ever has --resume with it."""

    def setUp(self) -> None:
        super().setUp()
        self.herdr.dead.add(self.tab_id("review"))                        # t3, shop's worker, has ended

    def write(self, manager: str) -> None:
        (self.shop / "initiative.toml").write_text(
            f'folder = "{self.folder}"\nlauncher = "sh -l"\n[parts]\nmanager = {{ {manager} }}\n')

    def opened(self):
        return [a["argv"] for c, a in self.herdr.calls if c == "terminal.open"]

    def test_a_worker_on_a_launcher_that_refuses_gets_the_assistant(self) -> None:
        self.write('tab = "im", resume = false')                         # inherits sh -l: it refuses too
        out = self.discuss()
        self.assertEqual(out["assistant"], "new")
        self.assertIn("t3 has ended, and its launcher, sh -l, refuses --resume (resume = false on parts.manager",
                      out["why"])
        (argv,) = self.opened()
        self.assertNotIn("--resume", argv)

    def test_a_worker_is_resumed_when_only_the_manager_s_own_launcher_refuses(self) -> None:
        self.write('tab = "im", resume = false, launcher = "sh -c true"')
        out = self.discuss()
        self.assertEqual(out["argv"][:4], ["sh", "-l", "--resume", "sess-123"])

    def test_resume_says_how_to_start_it_instead(self) -> None:
        self.write('tab = "im", resume = false')
        self.respond("shop.pricing-page", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        out = attention.resume(self.home, self.queue, "shop.pricing-page", self.herdr, self.clock.sleep, self.clock)
        self.assertIn("refuses --resume", out["error"])
        self.assertIn("Start it with `cos run shop manager`, or brief a worker", out["error"])
        self.assertNotIn("tab.new", [c for c, _ in self.herdr.calls])

    def test_resume_never_makes_a_second_initiative_manager(self) -> None:
        self.raise_as("t2", agent=False, opened_by="", key="launch", kind="question")
        self.respond("shop.launch", {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"}})
        self.term("shop", "im")["terminal"] = "t9"                       # it restarted
        self.herdr.labels["t9"] = self.herdr.labels.pop("t2")
        out = attention.resume(self.home, self.queue, "shop.launch", self.herdr, self.clock.sleep, self.clock)
        self.assertIn("shop's initiative manager runs (t9)", out["error"])

    def test_a_conversation_that_exits_at_once_is_an_error_not_resumed(self) -> None:
        self.herdr.exits = True
        out = self.discuss()
        self.assertNotIn("opened", out)
        self.assertEqual(out["error"], f"Its conversation didn't start: {MovingHerdr.REFUSED}")
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", []))  # nothing left below the item

    def test_an_assistant_that_exits_at_once_is_an_error_too(self) -> None:
        self.write('tab = "im", resume = false')
        self.herdr.exits = True
        out = self.discuss()
        self.assertIn(f"Its assistant didn't start either: {MovingHerdr.REFUSED}", out["error"])
        item, _ = attention.load(self.queue, "shop.pricing-page")
        self.assertNotIn("assistant_session", item)                      # nothing to resume next time


class CosParked(SplitBase):
    """`cos` on a part Discuss moved below an Attention item: shop's initiative manager (t2, tab im)
    sits in the owner's tab (desk). It runs: status says where, run starts no second one, stop and
    restart send it home first, and the hub still finds it as shop's initiative manager."""

    def setUp(self) -> None:
        super().setUp()
        self.raise_as("t2", agent=False, opened_by="", key="launch", kind="question")
        self.herdr.labels["t2"]["cos.session"] = "sess-im"
        self.out = io.StringIO()
        self.cos = cos_bin.Cos(self.home, herdr=self.herdr, out=self.out, child_out=-3,
                               sleep=self.clock.sleep, clock=self.clock)

    def park(self) -> None:
        self.assertEqual(self.discuss("shop.launch")["moved"], "t2")
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", ["t2"]))
        self.assertEqual(self.herdr.labels["t2"]["attention.space_name"], "shop")

    def said(self) -> str:
        return self.out.getvalue()

    def test_status_says_it_runs_below_the_item(self) -> None:
        self.park()
        self.assertEqual(self.cos.status_one("shop"), 0)
        self.assertIn(f"manager  running  agent, below an Attention item in {hub.MANAGER_SPACE} / desk", self.said())
        self.cos.status(None)
        self.assertIn("shop  2/2 running (manager, web)", self.said())

    def test_run_starts_no_second_one(self) -> None:
        self.park()
        self.assertEqual(self.cos.run("shop", ["manager"], light=True), 0)
        self.assertIn("shop manager: already running (below an Attention item in", self.said())
        self.assertFalse([c for c, _ in self.herdr.calls if c in ("tab.new", "space.new")])

    def test_its_space_closed_behind_it(self) -> None:
        shop = next(s for s in self.herdr.spaces if s["name"] == "shop")
        shop["tabs"] = shop["tabs"][:1]                                    # im was the space's only tab
        self.park()
        self.herdr.spaces.remove(shop)                                     # Herdr closes a space left empty
        self.assertEqual(self.cos.state(self.cos.load("shop"), self.cos.load("shop").parts["manager"],
                                        self.herdr.snapshot())[0], cos_bin.RUNNING)

    def test_only_its_own_initiative_s_tab(self) -> None:
        self.park()
        self.herdr.labels["t2"]["attention.space_name"] = "blog"          # a tab named im in another space
        self.cos.status_one("shop")
        self.assertIn("manager  stopped  agent, no tab im", self.said())

    def test_a_move_made_before_the_space_name_label(self) -> None:
        self.park()
        del self.herdr.labels["t2"]["attention.space_name"]               # found by the open space's id
        self.cos.status_one("shop")
        self.assertIn("manager  running  agent, below an Attention item", self.said())

    def test_back_home_it_is_in_its_tab_again(self) -> None:
        self.park()
        self.back()
        self.cos.status_one("shop")
        self.assertIn("manager  running  agent, tab im", self.said())

    def test_stop_sends_it_home_then_closes_its_tab(self) -> None:
        self.park()
        self.assertEqual(self.cos.stop("shop", ["manager"]), 0)
        self.assertIn(f"shop manager: it was below an Attention item in {hub.MANAGER_SPACE} / desk; "
                      "sent it back to tab im first", self.said())
        self.assertIn("shop manager: stopped (closed tab im)", self.said())
        self.assertNotIn("im", [t for t, _ in self.tabs("shop")])
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", []))
        self.assertNotIn("t2", self.herdr.snapshot().live)

    def test_stop_leaves_a_working_one_below_without_force(self) -> None:
        self.park()
        self.herdr.statuses["t2"] = "working"
        self.assertEqual(self.cos.stop("shop", ["manager"]), 1)
        self.assertIn(f"its agent is working below an Attention item in {hub.MANAGER_SPACE} / desk; "
                      "left it (--force closes it)", self.said())
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", ["t2"]))
        self.assertEqual(self.cos.stop("shop", ["manager"], force=True), 0)
        self.assertNotIn("t2", self.herdr.snapshot().live)

    def test_restart_sends_it_home_then_reopens_its_tab(self) -> None:
        self.park()
        self.assertEqual(self.cos.restart("shop", []), 0, self.said())
        self.assertIn("sent it back to tab im first", self.said())
        self.assertIn("shop manager: resuming conversation sess-im", self.said())
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", []))
        im = self.tabs("shop")[0]
        self.assertEqual(im[0], "im")
        self.assertNotEqual(im[1], ["t2"])                                # a new terminal, on its conversation
        self.assertIn("--resume=sess-im", self.herdr.tab_argv("shop", "im"))

    def test_restart_leaves_a_working_one_below(self) -> None:
        self.park()
        self.herdr.statuses["t2"] = "working"
        self.assertEqual(self.cos.restart("shop", []), 1)
        self.assertIn("left it (--when-idle waits, --force restarts it now)", self.said())
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", ["t2"]))

    def test_a_home_that_will_not_take_it_back_leaves_it_below(self) -> None:
        self.park()
        with mock.patch.object(attention, "send_back", side_effect=cos_bin.HerdrError("no such tab")):
            self.assertEqual(self.cos.stop("shop", ["manager"]), 1)
        self.assertIn("didn't go back to tab im (no such tab); nothing done", self.said())
        self.assertEqual(self.tabs(hub.MANAGER_SPACE)[1], ("desk", ["t2"]))

    def test_the_hub_finds_it_as_shop_s_initiative_manager(self) -> None:
        self.park()
        self.assertNotIn("cos.initiative", self.herdr.labels["t2"])     # placed by its home, not its labels
        im = hub.discover(self.herdr, self.home).initiative_manager("shop")
        self.assertEqual((im.id, im.space, im.tab), ("t2", hub.MANAGER_SPACE, "desk"))
        self.herdr.labels["t2"]["cos.initiative"] = "shop"               # as cos-mcp registers it today
        self.assertEqual(hub.discover(self.herdr, self.home).initiative_manager("shop").id, "t2")


class Said(unittest.TestCase):
    """The panel shows what became of an answer in plain words: no file paths, no internals."""

    def test_each_outcome_in_plain_words(self) -> None:
        cases = {
            "answered: /h/attention/closed/shop.k-1.md. shop's initiative manager isn't running (neither shop's "
            "initiative manager nor the manager is running): the answer waits in /h/attention/pending/1-shop.k.json, "
            "and the first of shop's initiative manager and the manager to start gets it":
                "Answered. shop's manager isn't running: it gets this when it starts.",
            "dropped: /h/attention/closed/shop.k-1.md. Sent to t2 (initiative manager of shop), which relays it to t3":
                "Dropped. Sent to shop's manager.",
            "answered: /h/attention/closed/k-1.md. Sent to t1 (the manager)": "Answered. Sent to the manager.",
            "/h/attention/closed/k-1.md: Granted by the owner for this exact call once, until 12:00: run it again.":
                "Answered. Allowed, once.",
            "answered: /h/x.md. Not sent: you are shop's initiative manager and recorded it": "Answered. Recorded.",
            "allow: /h/x.md. Its hub sends it to t4's Claude Code as the prompt's answer":
                "Answered. The waiting agent gets it now.",
            "answered: /h/x.md. something new": "Answered.",
        }
        for text, words in cases.items():
            with self.subTest(text=text[:40]):
                self.assertEqual(attention.said(text), words)
                self.assertNotIn("/h/", attention.said(text))
