"""Portfolio-only model settings over an already connected Codex runtime."""

from __future__ import annotations

import importlib
import io
import json
from unittest.mock import patch

from test_cos_mcp import Base, cos_mcp

codex_models = importlib.import_module("hubtools.codex_models")

SESSION = "01912345-1234-7123-8123-123456789abc"
ASTRA = "gpt-6.3-astra"
SOL = "gpt-6.2-sol"


class Control:
    def __init__(self, cwd: str) -> None:
        self.cwd = cwd
        self.session = SESSION
        self.state = "idle"
        self.model, self.effort = SOL, "medium"
        self.catalog_effort = "medium"
        self.update_is_observed = True
        self.commands = []

    def request(self, method, params):
        self.commands.append((method, params))
        if method == "thread/read":
            return {
                "thread": {
                    "id": self.session,
                    "cwd": self.cwd,
                    "status": {"type": self.state},
                    "model": self.model,
                    "reasoningEffort": self.effort,
                }
            }
        if method == "model/list":
            return {"data": [{"model": ASTRA, "supportedReasoningEfforts": [{"reasoningEffort": self.catalog_effort}]}]}
        if method == "thread/settings/update":
            if self.update_is_observed:
                self.model, self.effort = params["model"], params["effort"]
            return {}
        raise AssertionError(method)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def writes(self):
        return [params for method, params in self.commands if method == "thread/settings/update"]


class RuntimeModel(Base):
    def setUp(self):
        super().setUp()
        (self.home / "manager.toml").write_text('[codex_control]\nshop = "/fixture/private/control.sock"\n')
        self.manager = self.hub(self.home, "t1", channel=False)
        self.manager.register()
        self.im = self.hub(self.shop, "t2", channel=False)
        self.im.register()
        self.herdr.label("t2", {"cos.session": SESSION})
        self.herdr.cwd["t2"] = str(self.folder)
        self.herdr.cwd["t3"] = str(self.folder)
        snapshot = self.herdr.snapshot

        def with_codex():
            current = snapshot()
            current.live["t2"]["agent"] = "codex"
            current.live["t3"]["agent"] = "codex"
            return current

        self.herdr.snapshot = with_codex
        self.control = Control(str(self.folder))
        connector = patch.object(codex_models.codex_runtime, "connect", return_value=self.control)
        connector.start()
        self.addCleanup(connector.stop)

    def call_model(self, **args):
        return json.loads(self.manager.call("set_codex_model", {"initiative": "shop", **args}))

    def test_inventory_and_handler_require_the_registered_portfolio_manager(self):
        for actor, expected in ((self.manager, True), (self.im, False), (self.shell("t3"), False)):
            with self.subTest(role=actor.role):
                server = cos_mcp.Server(actor, out=io.StringIO())
                response = server.handle({"id": 1, "method": "tools/list"})
                self.assertEqual("set_codex_model" in {item["name"] for item in response["result"]["tools"]}, expected)
        with self.assertRaisesRegex(cos_mcp.Refused, "registered portfolio manager"):
            codex_models.change_model(self.im, "shop", ASTRA, "medium")
        self.herdr.label("t1", {"cos.pid": "999999"})
        with self.assertRaisesRegex(cos_mcp.Refused, "registered portfolio manager"):
            self.call_model(model=ASTRA, effort="medium")
        self.assertEqual(self.control.commands, [])

    def test_changes_only_the_exact_session_after_the_turn(self):
        self.control.state = "active"
        self.assertEqual(self.call_model(model=ASTRA, effort="medium")["state"], "pending")
        self.assertEqual(self.control.writes(), [])
        self.control.state = "idle"
        codex_models.advance_pending(self.manager)
        codex_models.advance_pending(self.manager)
        self.assertEqual(self.call_model()["state"], "applied")
        self.assertEqual(self.control.writes(), [{"threadId": SESSION, "model": ASTRA, "effort": "medium"}])
        self.assertEqual(self.herdr.calls, [])
        self.assertEqual(self.herdr.sent, [])

    def test_refuses_unavailable_model_or_effort_without_an_update(self):
        for model, effort in (("unsupported", "medium"), (ASTRA, "high")):
            with (
                self.subTest(model=model, effort=effort),
                self.assertRaisesRegex(cos_mcp.Refused, "target Codex account"),
            ):
                self.call_model(model=model, effort=effort)
        self.assertEqual(self.control.writes(), [])

    def test_waiting_request_cannot_follow_a_replaced_thread(self):
        self.control.state = "active"
        self.assertEqual(self.call_model(model=ASTRA, effort="medium")["state"], "pending")
        self.herdr.label("t2", {"cos.session": "01912345-1234-7123-8123-812345678abc"})
        self.control.state = "idle"
        codex_models.advance_pending(self.manager)
        self.assertEqual(self.call_model()["state"], "refused")
        self.assertEqual(self.control.writes(), [])

    def test_ack_without_effective_readback_is_not_applied_or_replayed(self):
        self.control.update_is_observed = False
        self.assertEqual(self.call_model(model=ASTRA, effort="medium")["state"], "unconfirmed")
        codex_models.advance_pending(self.manager)
        self.assertEqual(len(self.control.writes()), 1)

    def test_missing_socket_configuration_has_no_terminal_fallback(self):
        (self.home / "manager.toml").write_text("")
        with self.assertRaisesRegex(cos_mcp.Refused, "no control socket configured"):
            self.call_model(model=ASTRA, effort="medium")
        self.assertEqual(self.control.commands, [])
        self.assertEqual(self.herdr.sent, [])
