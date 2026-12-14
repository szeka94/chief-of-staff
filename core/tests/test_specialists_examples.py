"""The example classes can be copied into a store and read without launching."""

from __future__ import annotations

import runpy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from specialists import manifest, store

EXAMPLES = CORE / "examples" / "specialists"


class ExampleTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def copy_class(self, name: str) -> tuple[Path, manifest.SpecialistClass]:
        folder = store.class_dir(self.home, name)
        shutil.copytree(EXAMPLES / name, folder)
        cls, problems = manifest.load(folder)
        self.assertEqual(problems, [])
        assert cls is not None
        return folder, cls

    def test_card_class_and_rendering(self) -> None:
        folder, cls = self.copy_class("card")
        self.assertEqual((cls.mode, cls.lifetime, cls.skills), ("session", "on-demand", ("write-card",)))
        self.assertEqual(tuple(dict(cls.inputs)), ("to", "message"))
        self.assertEqual(cls.interface.required, ("brand/brand.toml",))
        self.assertEqual(cls.interface.optional, ("docs/voice.md",))
        self.assertEqual(cls.mcp, (("notes", manifest.McpSlot(False, "read", ("list",))),))
        self.assertEqual(cls.outward, ("mcp__*__send_*",))
        check = runpy.run_path(str(EXAMPLES / folder.name / "check.py"))
        sample = store.class_interface_sample(self.home, "card")
        tool = runpy.run_path(str(EXAMPLES / folder.name / "bin" / "make-card"))
        job, message = self.home / "job", self.home / "message.txt"
        message.write_text("Have a good day!\n")
        argv = ["make-card", "--interface", str(sample), "--job", str(job), "--to", "Ann", "--message", str(message)]
        with patch.object(sys, "argv", argv), patch.object(sys, "path", list(sys.path)), patch.dict(sys.modules):
            tool["main"]()
        self.assertEqual((job / "out/card.txt").read_text(), "Hello Ann,\n\nHave a good day!\n\nshop\n")
        self.assertEqual(check["read_brand"](sample / "brand/brand.toml"), ("shop", "Hello"))

    def test_card_interface_refuses_invalid_brand(self) -> None:
        folder, _ = self.copy_class("card")
        read_brand = runpy.run_path(str(EXAMPLES / folder.name / "check.py"))["read_brand"]
        brand = self.home / "brand.toml"
        for bad in ('name = "shop"\n', 'name = 3\ngreeting = "Hello"\n', 'name = "shop"\nname = "blog"\n'):
            with self.subTest(bad=bad):
                brand.write_text(bad)
                with self.assertRaises(ValueError):
                    read_brand(brand)

    def test_stamp_class_and_interface(self) -> None:
        folder, cls = self.copy_class("stamp")
        self.assertEqual((cls.mode, cls.skills, cls.rules), ("skills", ("stamp-document",), None))
        self.assertEqual(cls.interface.required, ("docs/stamp.txt",))
        read_stamp = runpy.run_path(str(EXAMPLES / folder.name / "check.py"))["read_stamp"]
        sample = store.class_interface_sample(self.home, "stamp")
        self.assertEqual(read_stamp(sample), "Reviewed for shop.")
        (sample / "docs/stamp.txt").write_text(" \n")
        with self.assertRaisesRegex(ValueError, "provide the text"):
            read_stamp(sample)
