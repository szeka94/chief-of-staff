"""Sequence allocation, rollover and recovery in the monthly log."""

from __future__ import annotations

import json
import multiprocessing
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.log import Log

_JAN = datetime(2030, 1, 31, 23, 59, tzinfo=timezone.utc).timestamp()
_FEB = _JAN + 60


def _write(folder, start, name):
    log = Log(folder, lambda: _JAN)
    start.wait(timeout=10)
    for serial in range(50):
        log.append({"type": "event", "id": f"{name}:{serial}"})


class LogTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / ".signals" / "bus" / "log"
        self.now = _JAN
        self.log = Log(self.folder, lambda: self.now)

    def test_empty_and_concurrent_writers(self):
        self.assertEqual(self.log.tail_seq(), 0)
        self.assertEqual(self.log.read(), [])
        self.assertFalse(self.folder.exists())
        ctx = multiprocessing.get_context("fork")
        start = ctx.Barrier(2)
        writers = [ctx.Process(target=_write, args=(self.folder, start, name)) for name in ("shop", "blog")]
        for writer in writers:
            writer.start()
        try:
            for writer in writers:
                writer.join(timeout=15)
                self.assertEqual(writer.exitcode, 0)
        finally:
            for writer in writers:
                if writer.is_alive():
                    writer.terminate()
                writer.join()
        records = self.log.read()
        self.assertEqual([record["seq"] for record in records], list(range(1, 101)))
        self.assertEqual(len({record["id"] for record in records}), 100)
        self.assertEqual(self.log.tail_seq(), 100)

    def test_incomplete_line_is_ignored_and_does_not_swallow_next_append(self):
        self.log.append({"type": "message", "body": "shop"})
        path = self.log.segments()[0]
        with path.open("ab") as stream:
            stream.write(json.dumps({"seq": 2, "type": "source"}).encode())
        self.assertEqual([record["seq"] for record in self.log.read()], [1])
        self.assertEqual(self.log.append({"type": "message", "body": "blog"}), 2)
        self.assertEqual([record["body"] for record in self.log.read()], ["shop", "blog"])

    def test_a_short_write_reserves_its_sequence_without_hiding_later_records(self):
        write = os.write
        with patch("bus.log.os.write", side_effect=lambda fd, line: write(fd, line[:10])) as short:
            with self.assertRaises(OSError):
                self.log.append({"type": "source"})
            short.assert_called_once()
        self.assertEqual(self.log.tail_seq(), 1)
        self.assertEqual(self.log.read(), [])
        self.assertEqual(self.log.append({"type": "source"}), 2)
        self.assertEqual([record["seq"] for record in self.log.read()], [2])

    def test_rollover_and_include_from_compressed_month(self):
        self.log.append({"type": "event", "id": "shop:1", "seq": 99})
        self.now = _FEB
        self.log.append({"type": "delivery", "event_id": "shop:1"})
        self.log.append({"type": "message", "to": "manager"})
        self.assertEqual([path.name for path in self.log.segments()], ["2030-01.jsonl", "2030-02.jsonl"])
        self.assertEqual([path.name for path in self.log.compress_closed_months()], ["2030-01.jsonl.gz"])
        self.assertEqual(self.log.compress_closed_months(), [])
        self.assertEqual([record["seq"] for record in self.log.read(2, include_seqs={1}, limit=2)], [1, 3])
        self.assertEqual(self.log.read(2, limit=0), [])
        self.assertEqual(self.log.read()[-1]["ts"], _FEB)
        self.assertEqual(self.log.tail_seq(), 3)
        self.assertEqual(self.log.append({"type": "source", "ts": _JAN}), 4)
        self.log.compress_closed_months()
        self.assertEqual([record["seq"] for record in self.log.read()], [1, 2, 3, 4])
