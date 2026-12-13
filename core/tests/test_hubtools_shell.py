"""Shell commands choose the home that the entry was called through."""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hubtools.shell import cli


class ShellTests(unittest.TestCase):
    def test_agents_uses_the_invoked_entrys_home(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"HC_TERMINAL_ID": "shop"}, clear=True):
            home = Path(tmp)
            cmd = home / "core" / "bin" / "cos-mcp.py"
            make_hub = Mock()
            make_hub.return_value.list_agents.return_value = "nobody running"
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli(["agents"], str(cmd), make_hub), 0)
            self.assertEqual(out.getvalue(), "nobody running\n")
            make_hub.assert_called_once_with(home, me="shop")
