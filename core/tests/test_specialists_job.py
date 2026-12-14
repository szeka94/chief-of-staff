"""Verify job input validation and the open record without a launch."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from specialists import job, store
from specialists.manifest import Interface, JobInput, SpecialistClass


class Jobs(unittest.TestCase):
    def test_inputs_and_record(self):
        with TemporaryDirectory() as temp:
            home = Path(temp)
            ref = store.HomeRef.for_initiative("shop")
            cls = SpecialistClass(
                "card",
                1,
                "Make a card",
                "session",
                (),
                Interface((), (), "check", 1),
                "sha",
                inputs=(
                    ("to", JobInput("text", "Recipient", True)),
                    ("message", JobInput("file", "Words", True)),
                    ("assets", JobInput("folder", "Images", False)),
                    ("link", JobInput("url", "Link", False)),
                ),
            )
            name = "2030-03-12-card"
            folder = store.job_dir(home, ref, "card", name)
            folder.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "needs input 'to'"):
                job.load(home, ref, cls, name)
            inputs = folder / "inputs.toml"
            inputs.write_text('[inputs]\nto = "Ann"\nmessage = "words.md"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "valid file"):
                job.load(home, ref, cls, name)
            (folder / "words.md").write_text("Hello", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "needs a brief"):
                job.load(home, ref, cls, name)
            (folder / "brief.md").write_text("Make the card", encoding="utf-8")
            with inputs.open("a", encoding="utf-8") as out:
                out.write('assets = "."\nlink = "https://example.test/card"\n')
            prepared = job.load(home, ref, cls, name)
            job.record_open(prepared, opened_by="t2", harness="pi", at="2030-03-12", session="")
            self.assertEqual(json.loads(prepared.record.read_text(encoding="utf-8"))["state"], "open")
            with self.assertRaises(FileExistsError):
                job.record_open(prepared, opened_by="t3", harness="pi", at="2030-03-12", session="")
            with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
                job.load(home, ref, cls, "../draft")
