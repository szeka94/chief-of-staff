"""The stdio handshake carries the profile slice."""

from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import AGENT, Spool
from hubtools import Hub
from hubtools.server import Server


class OwnerHubTests(unittest.TestCase):
    """Test profile visibility through the wire handshake."""

    def test_initialize_only_includes_the_sessions_owner_slice(self) -> None:
        """The hub reads the manager's profile for all roles, including in log and bus mode."""
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            shop = home / "shop"
            shop.mkdir()
            (home / "manager.toml").write_text('[hub]\nmessages = "log"\n[signals]\nengine = "bus"\n', encoding="utf-8")
            (shop / "manager.toml").write_text(
                f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{home}"\n', encoding="utf-8"
            )
            (home / "owner.toml").write_text(
                '[owner]\nname = "Ann"\nlanguage = "English"\ntimezone = "Etc/UTC"\n'
                'company = "Acme"\ntools = ["mail"]\n',
                encoding="utf-8",
            )
            for folder, role in (
                (home, "manager"),
                (shop, "initiative-manager"),
                (shop, AGENT),
                (home, "ticket-agent"),
            ):
                with self.subTest(role=role):
                    session = Hub(folder, role=role, herdr=Mock(), spool=Spool(home / "hub"))
                    server = Server(session, out=io.StringIO())
                    result = server.handle({"id": 1, "method": "initialize"})
                    text = result["result"]["instructions"]
                    self.assertIn("The owner is Ann. Answer in English. Their time zone is Etc/UTC", text)
                    self.assertEqual("Acme" in text, session.manages)
                    self.assertEqual("daily tools are: mail" in text, session.manages)
