"""Every worker can load how to review its own change; a manager doesn't have it."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import test_cos_mcp


class Review(test_cos_mcp.Base):
    def test_a_worker_loads_the_text_of_the_skill(self):
        worker = test_cos_mcp.cos_mcp.Hub.session(self.home, True, herdr=self.herdr, me="t9", initiative="shop")
        self.assertTrue(worker.call("review_guide", {}).startswith("# Review your change before the pull request"))
        self.assertNotIn("review_guide", [tool["name"] for tool in self.hub(self.home, "t1").tools()])


if __name__ == "__main__":
    unittest.main()
