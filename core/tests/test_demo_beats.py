"""Exercise beat ordering, validation and checks without starting sessions."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.beats import CheckContext, load_beats, render_beats_table, verify_after
from demo.model import parse_beat


class BeatsTests(unittest.TestCase):
    def test_order_and_schema(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            with self.assertRaisesRegex(ValueError, "no beat files"):
                load_beats(directory)
            for stem in ("020-message", "010-status"):
                row = {
                    "version": 1,
                    "id": stem,
                    "phase": "D3",
                    "title": "Shop",
                    "cue": [],
                    "after": [{"check": "guard_clean"}],
                    "see": "Ann | shop",
                }
                (directory / f"{stem}.json").write_text(json.dumps(row))
            beats = load_beats(directory)
            self.assertEqual([beat.id for beat in beats], ["010-status", "020-message"])
            self.assertIn(r"| `010-status` · Shop | Ann \| shop |", render_beats_table(beats))
            (directory / "030-message.json").write_text(json.dumps(row))
            with self.assertRaisesRegex(ValueError, "030-message.json"):
                load_beats(directory)
            for change in (
                {"version": True},
                {"cue": [{"op": "other"}]},
                {"after": []},
                {"after": [{"check": "attention_item", "state": "bad", "contains": "shop"}]},
            ):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    parse_beat({**row, **change}, row["id"])

    def test_checks(self):
        with TemporaryDirectory() as folder:
            log = Path(folder)
            checks = [
                {"check": "result", "agent": "manager", "tool": "status", "contains": "shop", "is_error": False},
                {"check": "gate", "agent": "manager", "decision": "deny"},
                {"check": "push", "agent": "manager", "kind": "fyi", "contains": "Ann"},
                {"check": "tabs", "space": "shop", "names": ["manager"]},
                {"check": "attention_item", "state": "open", "contains": "shop"},
                {"check": "unchanged_home"},
                {"check": "guard_clean"},
            ]
            beat = parse_beat(
                {
                    "version": 1,
                    "id": "010-status",
                    "phase": "D3",
                    "title": "Shop",
                    "cue": [],
                    "after": checks,
                    "see": "Ann",
                },
                "010-status",
            )
            bad = CheckContext(log, lambda _: [], lambda _: [], lambda: False, lambda: ["hc"])
            self.assertEqual(len(verify_after(beat, bad)), len(checks))
            rows = [
                {"type": "status"},
                {"type": "result", "tool": "status", "text": "shop", "is_error": False},
                {"type": "gate", "decision": "deny"},
                {"type": "push", "params": {"content": "Ann", "meta": {"kind": "fyi"}}},
            ]
            (log / "manager.jsonl").write_text("\n".join(map(json.dumps, rows)))
            good = CheckContext(log, lambda _: ["manager"], lambda _: [{"title": "shop"}], lambda: True, list)
            self.assertEqual(verify_after(beat, good), [])
            self.assertEqual(len(verify_after(beat, bad)), 4)
