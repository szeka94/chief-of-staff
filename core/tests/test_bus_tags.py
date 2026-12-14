"""Audit recorded tags without rewriting them."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.tags import report, tag_counts, unknown_tags


class TagsTest(unittest.TestCase):
    def test_counts_exclude_global_and_invalid_tags(self) -> None:
        records = [{"tag": tag} for tag in ("shop", "blog", "blog", "", None, [])] + [{}]
        self.assertEqual(tag_counts(records), {"shop": 1, "blog": 2})
        self.assertEqual(unknown_tags(iter(records), {"shop"}), {"blog": 2})

    def test_report_has_a_closed_window_and_handles_a_missing_or_partial_log(self) -> None:
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "log.jsonl"
            now = 30 * 86400
            self.assertEqual(report(log, {"shop"}, now), [])
            data = "\n".join(
                (
                    '{"ts": 0, "tag": "shop"}',
                    '{"ts": 1, "tag": "blog"}',
                    '{"ts": -1, "tag": "blog"}',
                    f'{{"ts": {now + 1}, "tag": "blog"}}',
                    "null",
                    '{"tag": "blog"}',
                    '{"ts": ',
                )
            )
            log.write_text(data, encoding="utf-8")
            self.assertEqual(report(log, {"shop"}, now), ["blog: 1 (unknown)", "shop: 1"])
            self.assertEqual(log.read_text(encoding="utf-8"), data)
