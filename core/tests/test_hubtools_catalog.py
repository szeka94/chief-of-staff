"""The catalog discovers tools by module but emits them in wire order."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import AGENT, Spool
from hubtools import Hub, catalog


class CatalogTests(unittest.TestCase):
    def test_discovers_a_new_module_without_a_module_registry(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("shop.py", "blog.py", "acme.py", "_private.py", "not_code.txt"):
                (folder / name).touch()
            (folder / "not_a_module.py").mkdir()
            first = Mock(return_value={"shop": {"name": "shop"}})
            second = Mock(return_value={"blog": {"name": "blog"}})
            load = Mock(
                side_effect={
                    "hubtools.shop": SimpleNamespace(specs=first),
                    "hubtools.blog": SimpleNamespace(specs=second),
                    "hubtools.acme": SimpleNamespace(),
                }.__getitem__
            )
            session = SimpleNamespace(tool_folder=folder, load_tool_module=load)
            with patch.object(catalog, "ORDER", ("shop", "absent", "blog")):
                self.assertEqual(catalog.tools(session), [{"name": "shop"}, {"name": "blog"}])
            first.assert_called_once_with(session)
            second.assert_called_once_with(session)
            self.assertEqual(
                [call.args[0] for call in load.call_args_list],
                [
                    "hubtools.acme",
                    "hubtools.blog",
                    "hubtools.shop",
                ],
            )

    def test_hub_uses_discovered_specs_with_its_own_handlers(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            h = Hub(home, role=AGENT, herdr=Mock(), spool=Spool(home / "hub"))
            specs = catalog.tools(h)
            names = [tool["name"] for tool in specs]
            self.assertEqual(names, [tool["name"] for tool in h.tools()])
            self.assertEqual(
                names,
                ["send", "feedback_guide", "feedback", "list_agents", "raise", "answer", "attention", "review_guide"],
            )
            self.assertEqual(h.tools()[0]["handler"], h.send)
