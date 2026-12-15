"""The scripted source speaks the normal source protocol in process."""

from __future__ import annotations

import json
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "demo"))

from feed_source import main


class SourceTest(unittest.TestCase):
    def test_poll_filters_released_rows_and_resumes_the_bookmark(self) -> None:
        with TemporaryDirectory() as temp:
            demo = Path(temp)
            feed = demo / "feed"
            feed.mkdir()
            (feed / "events.jsonl").write_text(
                '{"source":"orders","key":"one"}\n{"source":"notices","key":"two"}\n{"source":"orders","key":"three"}\n'
            )
            (feed / "cursor.json").write_text('{"released":[0,1,2]}')
            request = {"bookmark": [2], "config": {"name": "orders", "manager_home": str(demo / "home")}}
            output = StringIO()
            with patch("sys.stdin", StringIO(json.dumps(request))), redirect_stdout(output):
                main()
            self.assertEqual(
                [json.loads(line) for line in output.getvalue().splitlines()], [{"key": "one"}, {"bookmark": [0, 2]}]
            )
