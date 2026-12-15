"""Hub arguments carry an opted-in place down to the MCP child."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub


class HubPlace(unittest.TestCase):
    def test_an_initiative_inherits_its_managers_spool(self):
        with TemporaryDirectory() as folder, patch.dict("os.environ", {"HOME": folder}, clear=True):
            home = Path(folder) / "blog"
            child = home / "initiatives" / "shop"
            child.mkdir(parents=True)
            (child / "manager.toml").write_text(
                f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{home}"\n',
                encoding="utf-8",
            )
            before = hub.claude_args(child)
            (home / "manager.toml").write_text('[machine]\nkey = "blog"\n', encoding="utf-8")
            keyed = hub.claude_args(child)
            self.assertEqual(len(keyed), len(before))
            self.assertEqual(keyed[1], before[1])
            server = json.loads(keyed[0].split("=", 1)[1])["mcpServers"]["cos"]
            self.assertEqual(server.pop("env"), {"COS_HUB_DIR": str(Path(folder) / ".local/state/cos-hub-blog")})
            self.assertEqual(server, json.loads(before[0].split("=", 1)[1])["mcpServers"]["cos"])
