"""Check send's reply contract and the entries produced by the shadow writer."""

from __future__ import annotations

import io
import sys
from contextlib import redirect_stderr
from itertools import chain, repeat
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.log import Log
from hub import MANAGER
from hubtools.base import Refused
from test_cos_mcp import Base


class ShadowSendTests(Base):
    def setUp(self):
        super().setUp()
        self.bus = self.home / ".signals" / "bus"
        self.bus.mkdir(parents=True)
        self.log = Log(self.bus / "log", lambda: self.t[0])

    def test_pushed_filed_task_logs_once_with_normalized_fields(self):
        manager = self.hub(self.home, "t1")
        im = self.hub(self.shop, "t2")
        reply = manager.send(" shop ", " Details. ", " TASK ", "Ship   it")
        record = next((self.shop / "inbox").glob("*.md"))
        self.assertEqual(
            reply,
            f"queued for t2 (initiative manager of shop, shop / im). Recipient receipt unconfirmed. Filed: {record}",
        )
        self.assertEqual(im.dispatch.run_once(), 1)
        (entry,) = self.log.read()
        self.assertEqual(entry["to"], "im.shop")
        self.assertEqual(entry["kind"], "task")
        self.assertEqual(entry["title"], "Ship it")
        self.assertEqual(entry["body"], "Details.")
        self.assertEqual(entry["file"], str(record))
        self.assertEqual(entry["from"], {"id": "t1", "role": MANAGER, "session": "", "initiative": ""})

    def test_without_bus_state_send_never_appends(self):
        self.bus.rmdir()
        manager = self.hub(self.home, "t1")
        with patch.object(Log, "append") as append:
            self.assertEqual(
                manager.send("t3", "First."),
                "typed into t3 (ticket agent of shop, shop / review). Recipient receipt unconfirmed.",
            )
        append.assert_not_called()
        self.assertFalse(self.bus.exists())

    def test_a_report_keeps_its_quiet_reply(self):
        im = self.hub(self.shop, "t2")
        reply = im.send("manager", "Details.", "report", "Shop update")
        record = next((self.shop / "outbox").glob("*.md"))
        self.assertEqual(
            reply,
            f"queued: {record}. A report is low priority: it doesn't wake the manager; its signal "
            "watch brings it in with its next wake or briefing. Something that can't wait is an "
            "escalation (or a decision for the owner).",
        )
        self.assertEqual(self.queued("t1"), [])
        (entry,) = self.log.read()
        self.assertEqual((entry["kind"], entry["to"], entry["file"]), ("report", "manager", str(record)))
        self.assertFalse((self.shop / ".signals").exists())

    def test_worker_to_manager_logs_only_the_copy_that_was_sent(self):
        self.herdr.labels["t3"] = {"cos": "1", "cos.role": "agent", "cos.session": "s-3"}
        worker = self.hub(self.shop, "t3", agent=True)
        sent = "queued for t1 (manager, 👑 manager / manager). Recipient receipt unconfirmed."
        self.assertEqual(worker.send("manager", "Question?"), sent)
        self.herdr.dead.add(self.tab_id("im"))
        self.assertEqual(
            worker.send("manager", "Update."), sent + "\nNo copy: shop's initiative manager isn't running."
        )
        first, second = self.log.read()
        self.assertEqual((first["cc"], second["cc"]), (["im.shop"], []))
        self.assertEqual(first["from"]["session"], "s-3")
        self.assertEqual(len(self.queued("t2")), 1)

    def test_append_failure_keeps_typed_and_queued_replies(self):
        manager = self.hub(self.home, "t1")
        target = "t3 (ticket agent of shop, shop / review)"
        with redirect_stderr(io.StringIO()) as err, patch.object(Log, "append", side_effect=OSError):
            self.assertEqual(manager.send("t3", "First."), f"typed into {target}. Recipient receipt unconfirmed.")
            self.herdr.blocked.add("t3")
            self.assertEqual(
                manager.send("t3", "Next."),
                f"queued for {target}. Recipient receipt unconfirmed.",
            )
        self.assertEqual(err.getvalue().count("could not append to the bus message log"), 2)
        self.assertEqual(len(self.herdr.sent), 1)
        self.assertEqual(len(self.queued("t3")), 1)

    def test_filed_while_manager_is_down(self):
        self.herdr.dead.add(self.tab_id("manager"))
        reply = self.hub(self.shop, "t2").send("manager", "Details.", "decision", "Shop update")
        record = next((self.shop / "outbox").glob("*.md"))
        self.assertEqual(reply, f"filed: {record}. The manager isn't running in Herdr; its signal watch picks it up.")
        self.assertEqual(self.log.read()[0]["to"], "manager")

    def test_a_filed_task_keeps_its_reply_whether_or_not_wake_finds_the_agent(self):
        manager = self.hub(self.home, "t1")
        im = manager.directory().initiative_manager("shop")
        self.herdr.dead.add(self.tab_id("im"))
        original = manager.directory()
        woken = type(original)([*original.agents.values(), im])
        for after, extra in ((original, ""), (woken, "\nThe message goes to it as t2 as well.")):
            with self.subTest(extra=extra):
                directories = chain([original], repeat(after))
                with (
                    patch.object(manager, "directory", side_effect=directories),
                    patch.object(manager, "wake", return_value="Wake result."),
                ):
                    reply = manager.send("shop", "Details.", "task", "Ship it")
                    record = self.log.read()[-1]["file"]
                    self.assertEqual(reply, f"filed: {record}. Wake result.{extra}")
        self.assertEqual([entry["to"] for entry in self.log.read()], ["im.shop", "im.shop"])
        self.assertEqual(len(self.queued("t2")), 1)

    def test_refusals_keep_their_exact_text_and_do_not_log(self):
        manager = self.hub(self.home, "t1")
        im = self.hub(self.shop, "t2")
        self.herdr.dead.add(self.tab_id("im"))
        for sender, args, expected in (
            (manager, ("shop", " "), "body is empty"),
            (manager, ("t99", "Hi"), "no live agent 't99' (list_agents shows whom you may message)"),
            (im, ("t5", "Hi"), "t5: an initiative manager messages the manager and shop's agents only"),
            (manager, ("shop", "Hi"), "shop isn't running: only a task or ticket is filed for it (and starts it)"),
            (manager, ("shop", "Hi", "task"), "title is empty"),
        ):
            with self.subTest(args=args), self.assertRaises(Refused) as ctx:
                sender.send(*args)
            self.assertEqual(str(ctx.exception), expected)
        self.assertEqual(self.log.read(), [])
