"""Exercise the specialist launch envelope and message rules in process."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hubtools import specialist_role as role
from test_cos_mcp import hub


class SpecialistRole(unittest.TestCase):
    def test_identity(self):
        who = role.Identity("card", "shop", "2030-03-12-card")
        self.assertEqual(role.identity(who.env(), "shop"), who)
        self.assertEqual(who.labels(), {"cos.specialist": "card", "cos.home": "shop", "cos.job": "2030-03-12-card"})
        self.assertIsNone(role.identity({}, "shop"))
        with self.assertRaisesRegex(ValueError, "invalid specialist"):
            role.identity(who.env(), "blog")

    def test_message_limits(self):
        manager = hub.Agent("t1", hub.MANAGER)
        im = hub.Agent("t2", hub.INITIATIVE_MANAGER, "shop")
        outsider = hub.Agent("t3", hub.INITIATIVE_MANAGER, "blog")
        worker = hub.Agent("t4", hub.AGENT, "shop")
        instance = hub.Agent("t5", hub.SPECIALIST, "shop", opened_by=im.id)
        self.assertEqual(role.may_message(instance, im), "")
        for peer in (manager, outsider, worker):
            self.assertTrue(role.may_message(instance, peer))
        instance.opened_by = manager.id
        self.assertEqual(role.may_message(instance, manager), "")
        owner = hub.Agent("t6", hub.SPECIALIST)
        self.assertEqual(role.may_message(owner, manager), "")
        self.assertTrue(role.may_message(owner, im))
