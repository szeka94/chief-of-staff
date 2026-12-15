"""The in-memory MCP streams deliver exact lines and synchronous replies."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from demo.standin_io import Frames, Requests, Screen


class WireTest(unittest.TestCase):
    def test_frames_and_requests(self) -> None:
        frames = Frames()

        class Server:
            def handle(self, row: dict[str, object]) -> dict[str, object] | None:
                return {"id": row["id"]} if "id" in row else None

            def write(self, row: dict[str, object]) -> None:
                frames.write(json.dumps(row) + "\n")

        requests = Requests(Server())
        self.assertEqual(requests.write('{"id": 1}\n'), 10)
        requests.flush()
        frames.flush()
        self.assertEqual(requests.write("{}\n"), 3)
        self.assertEqual(frames.readline(), '{"id": 1}\n')
        self.assertEqual(frames.readline(), "")

    def test_screen_forwards_output(self) -> None:
        output: list[str] = []
        self.assertEqual(Screen(output.append).write("Shop"), 4)
        self.assertEqual(output, ["Shop"])
