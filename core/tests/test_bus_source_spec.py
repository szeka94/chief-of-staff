"""Source declaration discovery and immutable hash approvals."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.source_spec import approve_program, load_all, load_approved, spec_sha256

LEGACY = "from watch import Source as Classic\nclass Orders(Classic):\n    every = 120\n"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class SourceSpecTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        self.root = Path(temp.name) / "root"
        self.bus = self.home / ".signals/bus"
        self.shop = self.home / "initiatives/shop"
        write(
            self.shop / "manager.toml", f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.home}"'
        )

    def test_scope_overrides_and_replacements(self):
        for stem in ("orders", "initiative_inbox", "blog", "acme"):
            write(self.root / f"core/sources/{stem}.py", LEGACY)
        write(self.root / "core/sources/empty.py", "# no classes\n")
        write(self.home / "sources/blog.py", "")
        write(self.shop / "sources/acme.py", "")
        program = write(self.root / "core/bus-sources/payout.py", "raise AssertionError('must not import')\n")
        write(program.with_suffix(".toml"), 'schedule = "daily 08:00"\nreplaces = ["orders"]\n')
        local = write(self.shop / "sources/orders.py", LEGACY)
        specs = {item.name: item for item in load_all(self.home, self.root, self.bus)}
        self.assertEqual(set(specs), {"acme", "payout", "shop.blog", "shop.initiative_inbox", "shop.orders"})
        self.assertEqual(specs["shop.orders"].scope, "shop")
        self.assertEqual(specs["shop.orders"].program, local)
        self.assertEqual(specs["shop.orders"].argv[-3:], (str(self.root / "core/lib"), str(local), str(self.shop)))
        self.assertEqual(specs["shop.blog"].schedule.interval, 120)
        self.assertEqual(specs["payout"].schedule.form, "daily")

    def test_approvals_and_sidecar(self):
        for target, relative in (
            ("orders", "sources/orders.py"),
            ("shop.orders", "initiatives/shop/sources/orders.py"),
            ("lookup:books", "signals/lookups/books.py"),
        ):
            program = write(self.home / relative, "raise AssertionError('must not import')\n")
            config = 'secrets = ["SHOP_KEY"]\ntimeout = 12\naccess = "read"\n'
            if not target.startswith("lookup:"):
                config += 'schedule = "every 5m"\non_missed = "skip"\n'
            sidecar = write(program.with_suffix(".toml"), config)
            approved = approve_program(self.home, self.bus, target, now=2)
            self.assertEqual(approved.rel_path, relative)
            self.assertEqual(approved.approved_at, 2)
            self.assertEqual(load_approved(self.bus)[relative], spec_sha256(program, sidecar))
        orders = self.home / "sources/orders.py"
        first = load_all(self.home, self.root, self.bus)[0]
        self.assertEqual((first.secrets, first.timeout, first.on_missed), (("SHOP_KEY",), 12, "skip"))
        self.assertEqual(first.approved_sha, spec_sha256(orders))
        write(orders, "# changed\n")
        self.assertNotEqual(first.approved_sha, spec_sha256(orders))
        record = approve_program(self.home, self.bus, "sources/orders.py", now=3)
        write(orders.with_suffix(".toml"), 'schedule = "every 6m"\n')
        self.assertNotEqual(record.sha256, spec_sha256(orders))
        self.assertEqual(len(load_approved(self.bus)), 3)

    def test_reject_traversal_and_invalid_declaration(self):
        with self.assertRaises(ValueError):
            approve_program(self.home, self.bus, "sources/../orders.py", now=1)
        program = write(self.home / "sources/orders.py", LEGACY)
        for declaration in (
            'schedule = "every 0s"',
            'timeout = true\nschedule = "every 1m"',
            'schedule = "every 1m"\naccess = "write"',
        ):
            write(program.with_suffix(".toml"), declaration)
            with self.subTest(declaration=declaration), self.assertRaises(ValueError):
                load_all(self.home, self.root, self.bus)

    def test_disabled_and_enabled_legacy_timer(self):
        program = self.root / "core/sources/timer.py"
        timer = (
            "from watch import Source\nMINUTES = {}\nif MINUTES > 0:\n"
            "    class Timer(Source):\n        every = MINUTES * 60\n"
        )
        write(program, timer.format(0))
        self.assertEqual(load_all(self.home, self.root, self.bus), [])
        write(program, timer.format(2))
        self.assertTrue(all(spec.schedule.interval == 120 for spec in load_all(self.home, self.root, self.bus)))
