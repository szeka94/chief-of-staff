"""Tests for the decision dispatcher (core/lib/dispatch.py): passthrough changes nothing, one that
decides answers the raiser as the owner's answer would, with who decided, and one that fails falls
back to the owner, said once as a signal line. Temp homes and the stand-in Herdr from test_cos only.
Run: python3 -m unittest discover -s core/tests"""

from __future__ import annotations

import io
import json
import os
import sys
import textwrap
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core" / "lib"))
sys.path.insert(0, str(ROOT / "core" / "sources"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import attention  # noqa: E402
import dispatch  # noqa: E402
import instance  # noqa: E402
from test_attention import AttentionBase, cli, item, time_now  # noqa: E402

DECIDES = """\
    from dispatch import DECIDED, Dispatcher, Routing


    class Autopilot(Dispatcher):
        def route(self, item, body, history):
            if item["kind"] == "approve":
                return Routing(DECIDED, {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"},
                                         "note": "Standing rule: tiers ship."}, decided_by="manager")
            return Routing()
"""

DECIDES_DECISIONS = """\
    from dispatch import DECIDED, Dispatcher, Routing


    class Autopilot(Dispatcher):
        def route(self, item, body, history):
            if item["kind"] == "decision":
                return Routing(DECIDED, {"note": "A."}, decided_by="manager")
            return Routing()
"""

# decides only what the owner already answered for the same key: the history in use
COPIES = """\
    from dispatch import DECIDED, Dispatcher, Routing


    class Copycat(Dispatcher):
        def route(self, item, body, history):
            for old in history.items():
                if old.get("key") == item["key"] and old.get("decided_by") == "owner" \\
                        and old.get("status") == "answered":
                    return Routing(DECIDED, old["answer"], decided_by="manager")
            return Routing()
"""

FAILS = """\
    from dispatch import Dispatcher


    class Broken(Dispatcher):
        def route(self, item, body, history):
            raise KeyError("rules")
"""

WRONG_ANSWER = """\
    from dispatch import DECIDED, Dispatcher, Routing


    class Sloppy(Dispatcher):
        def route(self, item, body, history):
            return Routing(DECIDED, {"choice": "Maybe"}, decided_by="manager")
"""


class DispatchBase(AttentionBase):
    def use(self, name: str, code: str = "") -> None:
        (self.home / "manager.toml").write_text(f'[attention]\ndispatcher = "{name}"\n', encoding="utf-8")
        if code:
            folder = self.home / dispatch.FOLDER
            folder.mkdir(exist_ok=True)
            (folder / f"{name}.py").write_text(textwrap.dedent(code), encoding="utf-8")

    def signals(self) -> list:
        inbox = self.home / ".signals" / "inbox"
        return [json.loads(p.read_text()) for p in sorted(inbox.glob("*.json"))] if inbox.is_dir() else []

    def closed(self) -> tuple:
        [path] = (self.queue / "closed").glob("*.md")
        return attention.loads(path.read_text())


class Passthrough(DispatchBase):
    def test_unset_or_named_it_changes_nothing(self) -> None:
        for named in (False, True):
            with self.subTest(named=named):
                if named:
                    self.use("passthrough")
                out = self.raise_as("t3", key=f"tiers-{int(named)}")
                self.assertTrue(out.startswith(f"raised shop.tiers-{int(named)}: it is in the owner's Attention list."))
                self.assertNotIn("dispatcher", out)
        self.assertEqual(len(attention.items(self.queue)), 2)
        self.assertFalse((self.queue / "closed").exists())
        self.assertEqual((self.herdr.sent, self.queued("t3"), self.signals()), ([], [], []))

    def test_the_choice(self) -> None:
        self.assertEqual(dispatch.configured(self.home), "passthrough")
        d, problem = dispatch.choose(self.home)
        self.assertEqual((d.name, problem), ("passthrough", ""))


class Deciding(DispatchBase):
    def test_a_decided_item_goes_through_the_initiative_manager_with_who_decided(self) -> None:
        self.use("autopilot", DECIDES)
        out = self.raise_as("t3")
        self.assertIn("raised shop.pricing-page, and decided by manager (dispatcher autopilot)", out)
        self.assertIn("Sent to t2 (initiative manager of shop), which relays it to t3", out)
        self.assertEqual(attention.items(self.queue), [])                    # never in the owner's list
        it, body = self.closed()
        self.assertEqual((it["status"], it["decided_by"], it["answered_via"]),
                         ("answered", "manager", "dispatcher autopilot"))
        self.assertEqual(it["answer"], {"choice": "Ship it", "answers": {"price": "$9", "who": "Ann"},
                                        "note": "Standing rule: tiers ship."})
        self.assertIn("## Decided by manager", body)
        self.assertEqual((self.herdr.sent, self.queued("t3")), ([], []))     # never straight to the raiser
        [msg] = [json.loads(p.read_text()) for p in self.queued("t2")]       # t2 listens: its hub pushes it
        self.assertEqual((msg["from"], msg["kind"]), ("owner", "answer"))
        self.assertEqual(msg["from_desc"], "manager, for the owner, through Attention's decision dispatcher")
        self.assertIn("manager (Attention's decision dispatcher, for the owner) answered", msg["body"])
        self.assertIn("Choice: Ship it", msg["body"])
        self.assertIn("Raised by: t3", msg["body"])
        self.assertEqual(self.signals(), [])

    def test_what_it_leaves_reaches_the_owner(self) -> None:
        self.use("autopilot", DECIDES)
        self.raise_as("t3", key="look", kind="review")
        self.assertEqual([i["id"] for i in attention.items(self.queue)], ["shop.look"])

    def test_the_attention_tool_shows_who_decided(self) -> None:
        self.use("autopilot", DECIDES)
        self.raise_as("t3")
        out = self.hub(self.shop, "t2").call("attention", {"state": "answered"})
        self.assertIn("answered by manager (dispatcher autopilot)", out)

    def test_it_reads_the_history(self) -> None:
        self.use("copycat", COPIES)
        self.raise_as("t3")
        self.assertEqual(len(attention.items(self.queue)), 1)               # nothing to copy yet: the owner
        self.respond("shop.pricing-page", {"choice": "Wait a week", "answers": {"price": "$12", "who": "Bob"}})
        out = self.raise_as("t3")                                           # the same question again
        self.assertIn("decided by manager", out)
        latest = attention.closed_items(self.queue)[0]
        self.assertEqual((latest["decided_by"], latest["answer"]["choice"]), ("manager", "Wait a week"))

    def test_a_decision_from_an_outbox_goes_to_its_initiative_manager(self) -> None:
        self.use("autopilot", DECIDES_DECISIONS)
        from test_attention import Decisions
        src, memory = Decisions.source(self), {}
        src.herdr, src.spool = self.herdr, self.spool
        src.poll(memory)                                                    # the baseline
        path = instance.write_entry(self.shop / "outbox", "decision", "shop", "Which provider?", "A or B?")
        os.utime(path, (time_now() - 60, time_now() - 60))
        src.poll(memory)
        self.assertEqual(attention.items(self.queue), [])
        it, _ = self.closed()
        self.assertEqual((it["decided_by"], it["answer"]["note"]), ("manager", "A."))
        self.assertEqual([m["kind"] for m in self.messages("t2")], ["answer"])


class FallingBack(DispatchBase):
    def assert_left_for_the_owner(self, out: str, why: str) -> None:
        self.assertIn("it is in the owner's Attention list", out)
        self.assertIn("left for the owner", out)
        self.assertIn(why, out)
        self.assertEqual([i["id"] for i in attention.items(self.queue)][-1:], ["shop.pricing-page"])
        [line] = self.signals()
        self.assertEqual((line["kind"], line["level"]), ("attention_dispatcher", "important"))
        self.assertIn(why, line["text"])

    def test_a_failing_dispatcher_falls_back_and_says_so_once(self) -> None:
        self.use("broken", FAILS)
        self.assert_left_for_the_owner(self.raise_as("t3"), "dispatcher broken: it failed: KeyError")
        self.raise_as("t3", key="again")
        self.assertEqual(len(self.signals()), 1)                             # said once, until it changes
        self.assertEqual(len(attention.items(self.queue)), 2)

    def test_an_unknown_dispatcher(self) -> None:
        self.use("nobody")
        self.assert_left_for_the_owner(self.raise_as("t3"), "dispatcher = 'nobody': no such dispatcher")

    def test_a_bad_name(self) -> None:
        (self.home / "manager.toml").write_text('[attention]\ndispatcher = "../x"\n', encoding="utf-8")
        self.assert_left_for_the_owner(self.raise_as("t3"), "a name of a-z, 0-9 and _")

    def test_a_file_that_does_not_load(self) -> None:
        self.use("typo", "def (:\n")
        self.assert_left_for_the_owner(self.raise_as("t3"), "dispatchers/typo.py doesn't load: SyntaxError")

    def test_an_answer_the_owner_could_not_give_either(self) -> None:
        self.use("sloppy", WRONG_ANSWER)
        self.assert_left_for_the_owner(self.raise_as("t3"), "'Maybe' is not one of the options")
        self.assertFalse((self.queue / "closed").exists())

    def test_it_may_not_decide_as_the_owner(self) -> None:
        self.use("autopilot", DECIDES.replace('decided_by="manager"', 'decided_by="owner"'))
        self.assert_left_for_the_owner(self.raise_as("t3"), "decided_by can't be the owner")

    def test_once_it_works_again_a_new_problem_is_said_again(self) -> None:
        self.use("broken", FAILS)
        self.raise_as("t3")
        self.use("passthrough")
        self.raise_as("t3", key="fine")
        self.assertFalse((self.queue / dispatch.PROBLEM).exists())
        self.use("broken", FAILS)
        self.raise_as("t3", key="later")
        self.assertEqual(len(self.signals()), 2)

    def test_the_cli_says_it_too(self) -> None:
        self.use("nobody")
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("sys.stdin", io.StringIO(json.dumps({**item(), "initiative": "acme"}))):
            rc = cli.main(["--queue", str(self.queue), "raise"])
        said = json.loads(out.getvalue())
        self.assertEqual((rc, said["id"], said["routed"]), (0, "acme.pricing-page", "owner"))
        self.assertIn("no such dispatcher", said["dispatch"])


if __name__ == "__main__":
    unittest.main()
