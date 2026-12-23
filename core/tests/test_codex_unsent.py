"""What a Codex worker's hub could not tell its manager comes as a signal."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

for part in ("lib", "sources"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / part))

import codex_unsent

from hubtools import worker_repo


class Unsent(unittest.TestCase):
    def test_each_is_said_once_and_refusals_are_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, memory = Path(tmp), {}
            (home / "manager.toml").write_text(
                f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{tmp}"\n'
            )
            source = codex_unsent.CodexUnsent()
            source.home = home
            self.assertEqual(source.poll(memory), [])
            log = home / worker_repo.LOG
            log.parent.mkdir()
            rows = [
                {"agent": "t5", "tool": tool, "why": f"{tool} \x1b[2J\u202efailed"}
                for tool in ("push", worker_repo.UNSENT)
            ]
            log.write_text("".join(json.dumps(row) + "\n" for row in rows) + '{"agent": "t6"')
            self.assertEqual([signal.text for signal in source.poll(memory)], ["t5: review \\x1b[2J\\u202efailed"])
            self.assertEqual(source.poll(memory), [])


if __name__ == "__main__":
    unittest.main()
