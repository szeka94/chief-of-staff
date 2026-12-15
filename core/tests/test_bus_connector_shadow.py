"""Mailbox shadow writes are journal records, not another delivery path."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.connector import Connector, ConnectorHooks
from bus.entries import DeliverySpec, make_delivery
from bus.levels import BusSettings
from bus.log import Log


class ShadowConnectorTest(unittest.TestCase):
    def test_shadow_message_does_not_push_or_block_signals(self) -> None:
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            pushed: list[str] = []
            hooks = ConnectorHooks(
                lambda _text, meta: pushed.append(meta["kind"]), lambda *_: None, 1, "shop", "channel"
            )
            connector = Connector(folder, "im.shop", clock=lambda: 1, settings=BusSettings(), hooks=hooks)
            connector.heartbeat()
            log = Log(folder / "log", lambda: 1)
            log.append(
                {
                    "type": "message",
                    "id": "msg-shop",
                    "from": {"id": "manager"},
                    "to": "im.shop",
                    "kind": "fyi",
                    "body": "Already sent through the mailbox.",
                }
            )
            log.append(make_delivery(DeliverySpec("orders:one", "im.shop", "fyi", "urgent", 1), 1))
            self.assertEqual(connector.pass_once(), 1)
            self.assertEqual(connector.pass_once(), 0)
            self.assertEqual(pushed, ["signals"])
