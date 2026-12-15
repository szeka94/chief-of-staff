"""Archive and reopen job metadata without reading archived conversations."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from agent_record import AgentRecord
from specialists import job, store

SESSION = "11111111-2222-4333-8444-555555555555"


class CloseRecord(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.hub = self.home / "hub"
        ref, name = store.HomeRef("shop"), "2030-03-12-card"
        self.prepared = job.locate(self.home, ref, "card", name)
        self.archive = store.job_transcripts(self.home, ref, "card", name)
        self.prepared.folder.mkdir(parents=True)
        self.live = AgentRecord(
            session=SESSION,
            harness="pi",
            initiative="shop",
            role="specialist",
            tab=name,
            space="shop",
            folder=str(self.home),
            opened_by="t2",
            tab_id="tb7",
            position=2,
            closed_at=42.0,
        )
        self.transcript = job.pi_sessions(self.prepared) / f"2030_{SESSION}.jsonl"
        self.transcript.parent.mkdir()
        self.transcript.write_bytes(b"first\n")
        self.manifest = self.hub / "assembly" / f"shop--{name}" / "manifest.json"
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_bytes(b"manifest one\n")
        job.record_open(self.prepared, opened_by="t2", harness="pi", at="2030-03-12", session=SESSION)

    def close(self, close_tab):
        job.record_close(
            self.prepared, self.live, self.archive, hub_dir=self.hub, user_home=self.home, close_tab=close_tab
        )

    def test_later_close_keeps_both_copies(self):
        def finish():
            self.transcript.write_bytes(b"first\nlast\n")

        self.close(finish)
        self.assertEqual(job.closed(self.prepared), self.live)
        self.assertEqual(json.loads(self.prepared.record.read_bytes())["closed_at"], 42.0)
        self.assertEqual((self.archive / self.transcript.name).read_bytes(), b"first\nlast\n")
        self.assertEqual((self.archive / "manifest.json").read_bytes(), b"manifest one\n")
        self.manifest.write_bytes(b"manifest two\n")
        job.record_reopen(self.prepared, job.Launch(self.live["tab"], self.manifest.read_text(encoding="utf-8")))
        with self.assertRaisesRegex(ValueError, "is not closed"):
            job.closed(self.prepared)
        self.manifest.unlink()
        self.close(lambda: self.transcript.write_bytes(b"second\n"))
        self.assertEqual((self.archive / self.transcript.name).read_bytes(), b"first\nlast\n")
        self.assertEqual((self.archive / "close-2" / self.transcript.name).read_bytes(), b"second\n")
        self.assertEqual((self.archive / "close-2" / "manifest.json").read_bytes(), b"manifest two\n")

    def test_missing_manifest_or_bad_session_leaves_job_open(self):
        close = Mock()
        self.manifest.unlink()
        with self.assertRaisesRegex(ValueError, "launch manifest was not found"):
            self.close(close)
        self.live["session"] = "not-this-session"
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.close(close)
        close.assert_not_called()
        self.assertFalse(self.archive.exists())

    def test_refuses_link_and_never_uses_archive_as_source(self):
        self.close(Mock())
        self.transcript.unlink()
        self.transcript.symlink_to(self.archive / self.transcript.name)
        with self.assertRaisesRegex(ValueError, "original conversation was not found"):
            job.conversation(self.prepared, self.live, self.home)

    def test_failed_tab_close_does_not_publish_closed_state(self):
        with self.assertRaisesRegex(RuntimeError, "tab still live"):
            self.close(Mock(side_effect=RuntimeError("tab still live")))
        self.assertFalse(self.archive.exists())
        with self.assertRaisesRegex(ValueError, "is not closed"):
            job.closed(self.prepared)
