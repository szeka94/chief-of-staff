"""Class rule binding, validation and the narrowing invariant."""

from __future__ import annotations

import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import policy
from specialists import class_policy as cp
from specialists import interface, manifest, store
from specialists.manifest import ClassPolicy, McpSlot


def _bash(text):
    return {"tool": "bash", "input": {"command": text}}


class ClassPolicyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.user = self.home / "user"
        self.user.mkdir()
        self.work = self.home / "shop"
        self.work.mkdir()
        self.rules = ClassPolicy(
            1,
            ("Bash(printf *)", "Read(./**)", "Write(./**)", "mcp__notes__*"),
            ("mcp__*__send_*",),
            ("Read(./hidden)",),
            ("Bash(make *)", "mcp__notes__*"),
        )
        self.slots = {"notes": McpSlot(False, "all", ())}
        self.bindings = {"notes": "notes-shop"}

    def effective(self, narrowing):
        return cp.effective(self.rules, narrowing, slots=self.slots, bindings=self.bindings)

    def decision(self, call, rules):
        return policy.check(
            self.home,
            "shop",
            "specialist",
            call,
            cwd=self.work,
            user_home=self.user,
            servers=("notes-shop", "notes-blog", "notes"),
            rule_source=lambda: rules,
        )["decision"]

    def test_narrowing_reader(self):
        self.assertEqual(cp.narrowing({"only": ["Read"]}), cp.Narrowing(only=("Read",)))
        for key in ("allow", "grants", "may_grant", "version", "other"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "unknown field"):
                cp.narrowing({key: []})
        with self.assertRaisesRegex(ValueError, "list of rules"):
            cp.narrowing({"only": "Read"})
        with self.assertRaisesRegex(ValueError, "bad rule"):
            cp.narrowing({"only": ["NoTool"]})
        with self.assertRaisesRegex(ValueError, "bad rule"):
            self.effective(cp.Narrowing(deny=("bad",)))

    def test_ceiling_and_unbound_slot(self):
        rules = self.effective(cp.Narrowing(only=("Read", "mcp__notes-shop__*")))
        self.assertEqual(rules.only_for("mcp__notes-shop__list"), ("mcp__notes-shop__*",))
        for rule in ("Bash(make)", "Bash(make cards)", "Bash(make *)", "mcp__notes-shop__list"):
            self.assertTrue(rules.covers_grant(rule), rule)
        for rule in ("Read", "Bash", "Bash(make*card)", "mcp__notes-blog__list", "mcp__*__*", "mcp__notes__*"):
            self.assertFalse(rules.covers_grant(rule), rule)
        self.bindings = {}
        without_slot = self.effective(cp.Narrowing())
        self.assertEqual(without_slot.servers, ())
        self.assertEqual(without_slot.ask, ())
        self.assertNotIn("mcp__notes__*", without_slot.allow)
        self.rules = ClassPolicy(1, (), (), (), ("Bash", "Read(./**)", "mcp__notes__send_*"))
        self.bindings = {"notes": "notes-shop"}
        ceiling = self.effective(cp.Narrowing())
        for rule in ("Bash(printf hi)", "Read(./**)", "mcp__notes-shop__send_card"):
            self.assertTrue(ceiling.covers_grant(rule), rule)
        self.assertFalse(ceiling.covers_grant("mcp__notes-shop__*"))

    def test_read_slot_intersects_both_class_allows_and_ceiling(self):
        self.slots["notes"] = McpSlot(False, "read", ("list",))
        result = self.effective(cp.Narrowing())
        self.assertEqual([r for r in result.allow if r.startswith("mcp__")], ["mcp__notes-shop__list"])
        self.assertEqual(result.ask, ("mcp__notes-shop__send_*",))
        self.assertFalse(result.covers_grant("mcp__notes-shop__*"))

    def test_no_narrowing_can_widen_the_class(self):
        pool = (
            ("deny", "Bash(printf stop)"),
            ("deny", "Read(./private)"),
            ("ask", "Write(./card)"),
            ("ask", "Bash(printf later)"),
            ("only", "Bash(printf other)"),
            ("only", "Bash(printf go)"),
            ("only", "Read(./card)"),
            ("only", "mcp__notes-shop__get"),
        )
        calls = [
            _bash(text)
            for text in (
                "printf go",
                "printf stop",
                "printf later",
                "printf other",
                "printf",
                "make cards",
                "rm card",
                "printf go; printf stop",
                "printf go && printf later",
                "printf go | printf go",
                "printf go && make cards",
                "sudo printf go",
                "MODE=card printf go",
                "PATH=card printf go",
                "printf 'two words'",
                "printf go; rm card",
            )
        ]
        calls += [
            {"tool": tool, "input": {"path": path}}
            for tool, path in itertools.product(
                ("read", "write", "edit"), ("card", "hidden", "private", "../card", "notes/card")
            )
        ]
        calls += [
            {"tool": f"mcp__{server}__{method}", "input": {}}
            for server, method in itertools.product(("notes-shop", "notes-blog", "notes"), ("list", "get", "send_card"))
        ]
        allowed = {}
        for bits in itertools.product((False, True), repeat=len(pool)):
            narrowing = cp.narrowing(
                {
                    kind: [rule for (key, rule), on in zip(pool, bits) if on and key == kind]
                    for kind in ("deny", "ask", "only")
                }
            )
            rules = self.effective(narrowing)
            current = {index for index, call in enumerate(calls) if self.decision(call, rules) == "allow"}
            for index, (kind, rule) in enumerate(pool):
                if not bits[index]:
                    continue
                # A second alternative of the same kind expands the filter, not the class.
                if kind == "only" and any(
                    on and other != index and key == "only" and candidate in rules.only_for(rule)
                    for other, (on, (key, candidate)) in enumerate(zip(bits, pool))
                ):
                    continue
                self.assertLessEqual(current, allowed[(*bits[:index], False, *bits[index + 1 :])], bits)
            allowed[bits] = current
            self.assertLessEqual(current, allowed[(False,) * len(pool)], bits)
        self.assertTrue(allowed[(False,) * len(pool)])
        self.assertLess(allowed[(True,) * len(pool)], allowed[(False,) * len(pool)])

    def test_only_alternatives_can_restore_but_not_exceed_class_allows(self):
        first = cp.Narrowing(only=("Bash(printf go)",))
        alternatives = cp.Narrowing(only=(*first.only, "Bash(printf other)", "Bash(make card)"))
        compound = _bash("printf go && printf other")
        self.assertEqual(self.decision(compound, self.effective(first)), "deny")
        self.assertEqual(self.decision(compound, self.effective(alternatives)), "allow")
        for text in ("make card", "printf go && make card"):
            self.assertEqual(self.decision(_bash(text), self.effective(alternatives)), "deny")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def write_specialist(home, ref):
    folder = store.class_dir(home, "card")
    folder.mkdir(parents=True)
    (folder / "specialist.toml").write_text(
        'name = "card"\nschema = 1\nsummary = "Makes cards"\nmode = "session"\n'
        'lifetime = "on-demand"\nmission = "mission.md"\npolicy = "policy.json"\n'
        '[interface]\ncheck = "python3 check.py"\n[mcp.notes]\naccess = "read"\ntools = ["list"]\n',
        encoding="utf-8",
    )
    (folder / "mission.md").write_text("Make a card.\n", encoding="utf-8")
    (folder / "check.py").write_text("", encoding="utf-8")
    write_json(
        folder / "policy.json",
        {"version": 1, "allow": ["Bash(printf *)", "mcp__notes__*"], "may_grant": ["Bash(make *)"]},
    )
    config = store.interface_config(home, ref, "card")
    config.parent.mkdir(parents=True)
    config.write_text(
        '[mcp]\nnotes = "notes-shop"\n[narrow]\nonly = ["Bash(printf card)", "Bash(make card)"]\n', encoding="utf-8"
    )
    path = home / "manager.toml" if ref.is_owner else home / "initiatives" / ref.initiative / "initiative.toml"
    path.write_text('[mcp.notes-shop]\ncommand = "notes-tool"\n', encoding="utf-8")
    specialist = manifest.load(folder).specialist
    snapshot = interface.load(home, ref, specialist)
    approved = {"by": "owner", "at": "2030-01-02T12:00", "attention": "card"}
    base = {"version": 1, "class": "card", "state": "onboarded", "approved": approved}
    write_json(store.class_onboarding(home, "card"), {**base, "class_sha": specialist.class_sha})
    write_json(
        store.instance_onboarding(home, ref, "card"),
        {
            **base,
            "home": ref.label,
            "check": {
                "ok": True,
                "class_sha": specialist.class_sha,
                "interface_sha": snapshot.interface_sha,
            },
        },
    )
    return config


class LoadTest(unittest.TestCase):
    def test_load_checks_current_onboarding(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ref = store.HomeRef.for_initiative("shop")
            config = write_specialist(root, ref)
            rules = cp.load(root, "card", "shop", user_home=root)
            self.assertEqual(rules.allow, ("Bash(printf *)", "mcp__notes-shop__list"))
            self.assertEqual(rules.only_for("Bash"), ("Bash(printf card)", "Bash(make card)"))
            config.write_text(config.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "interface needs a check"):
                cp.load(root, "card", "shop", user_home=root)
            with self.assertRaisesRegex(ValueError, "missing"):
                cp.load(root, "missing", "shop", user_home=root)
