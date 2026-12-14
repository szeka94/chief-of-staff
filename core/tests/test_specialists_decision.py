"""Rule precedence and per-part coverage without loading a policy file."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from specialists import decision


def _match(rule, part, kind):
    return rule == part or (kind == "default" and rule == f"default:{part}")


class DecisionTest(unittest.TestCase):
    def test_deny_precedes_signed_grant_and_ask(self):
        signed, allowances = Mock(return_value=True), Mock()
        rules = decision.Rules(("make",), ("list",), allowances)
        self.assertEqual(
            decision.decide(rules, ("list", "make"), _match, signed),
            ("deny", "make", "denied by policy"),
        )
        signed.assert_not_called()
        self.assertEqual(
            decision.decide(rules, ("list",), _match, signed),
            ("allow", "owner", "one-call grant from the owner"),
        )
        signed.assert_called_once_with()
        self.assertEqual(
            decision.decide(rules, ("list",), _match, lambda: False),
            ("deny", "list", decision.ASK_OWNER),
        )
        allowances.assert_not_called()

    def test_allow_and_default_cover_each_part_before_only_filters(self):
        def allowances():
            return ("list",), ("default:list", "default:read")

        rules = decision.Rules((), (), allowances, only=("list", "read", "make"), label="shop")
        self.assertEqual(
            decision.decide(rules, ("list", "read"), _match, lambda: False),
            ("allow", "list", "allowed by policy"),
        )
        self.assertEqual(
            decision.decide(rules, ("list", "make"), _match, lambda: False),
            ("deny", "", "no rule allows this call"),
        )
        once = Mock(return_value="read")
        rules = decision.Rules((), (), allowances, once, only=("list",), label="shop")
        self.assertEqual(
            decision.decide(rules, ("list", "read"), _match, lambda: False),
            ("deny", "narrowed", "outside what shop allows this specialist"),
        )
        once.assert_not_called()

    def test_once_is_a_fallback_for_an_uncovered_call(self):
        once = Mock(return_value="make")
        rules = decision.Rules((), (), lambda: (("list",), ()), once)
        self.assertEqual(decision.decide(rules, ("list",), _match, lambda: False).rule, "list")
        once.assert_not_called()
        self.assertEqual(
            decision.decide(rules, ("list", "make"), _match, lambda: False),
            ("allow", "make", "one-call grant"),
        )
        once.assert_called_once_with()
