"""Verify the messages-and-lifecycle beats against bookmarks and wire order."""

from __future__ import annotations

import sys
import unittest
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.beats import CheckContext, load_beats, play_beats
from demo.model import Beat


class HubBeatTests(unittest.TestCase):
    def test_th_cursors_and_startup_delivery_order(self):

        from bus import bookmarks
        from bus.log import Log
        from demo.model import MachineContext
        from demo.preflight import check_target
        from demo.tour import _prepare

        root = Path(__file__).resolve().parents[2]
        beats = load_beats(root / "core/demo/tour/beats")
        with TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            user = base / "user"
            user.mkdir()
            directory = base / "demo"
            ctx = MachineContext({"HOME": str(user)}, user, base, 42, root)
            tour = _prepare(check_target(directory, ctx), ctx)
            tour.start()
            bus = directory / "home/.signals/bus"
            marks, log = bus / "bookmarks", Log(bus / "log", tour.clock.now)
            for beat in beats:
                if beat.id.startswith("310-"):
                    before = bookmarks.get(marks, "im.shop")
                    tour.cue(beat)
                    after = bookmarks.get(marks, "im.shop")
                    self.assertEqual(after.signals, before.signals)
                    self.assertGreater(after.messages, before.messages)
                else:
                    tour.cue(beat)
                if beat.id.startswith("320-"):
                    break
            blog = (directory / "log/im.blog.jsonl").read_text().splitlines()
            message = next(i for i, row in enumerate(blog) if '"type": "push"' in row and "Blog draft waits" in row)
            signal = next(i for i, row in enumerate(blog) if '"type": "push"' in row and "orders:blog-draft" in row)
            self.assertLess(message, signal)
            report = next(row for row in log.read() if row.get("body") == "Blog report waits quietly.")
            mark = bookmarks.get(marks, "im.blog")
            self.assertGreaterEqual(mark.messages, report["seq"])
            self.assertNotIn(report["seq"], mark.held_messages)

    def test_report_keeps_both_cue_and_guard_failures(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            ctx = CheckContext(path, lambda _: [], lambda _: [], lambda: True, lambda: ["claude"])
            output = StringIO()
            beat = Beat("310-shop", "TH", "Shop", (), ({"check": "guard_clean"},), "Shop is ready.")
            report = play_beats(Mock(side_effect=ValueError("cue refused")), [beat], ctx, output)
            self.assertEqual(report.failed, (beat.id,))
            self.assertIn("cue refused; guard called: claude", output.getvalue())
