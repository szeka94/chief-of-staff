"""read_agent reads a Codex rollout past MAX_RECORD from its header and its tail."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import agent_read


class CodexTail(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "rollout.jsonl"
        rows = [{"type": "session_meta", "payload": {"id": "s"}}]
        rows += [{"type": "event_msg", "n": n, "pad": "x" * 40} for n in range(200)]
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows))

    def test_a_small_record_reads_whole(self) -> None:
        self.assertEqual(len(list(agent_read.records(self.path, codex_tail=True))), 201)

    def test_a_large_record_gives_its_header_then_whole_rows_of_its_tail(self) -> None:
        with patch.object(agent_read, "MAX_RECORD", 4000):
            with self.assertRaisesRegex(ValueError, "readable size"):
                list(agent_read.records(self.path))
            rows = list(agent_read.records(self.path, codex_tail=True))
        self.assertEqual(rows[0]["type"], "session_meta")
        tail = [row["n"] for row in rows[1:]]
        self.assertEqual(tail, list(range(tail[0], 200)))
        self.assertLess(len(tail), 200)
        self.assertGreater(len(tail), 10)


if __name__ == "__main__":
    unittest.main()
