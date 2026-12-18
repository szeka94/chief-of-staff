"""The pi stand-in supplies the same role slice without starting pi."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

CORE = Path(__file__).resolve().parents[1]


class PiPromptTests(unittest.TestCase):
    """Exercise the wrapper with a temporary adapter path and hub config."""

    def test_translation_adds_only_the_current_roles_slice(self) -> None:
        """Do not add an option until the profile exists; never pass private fields to a worker."""
        loader = importlib.machinery.SourceFileLoader("owner_pi_test", str(CORE / "harness/pi/bin/claude"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        wrapper = importlib.util.module_from_spec(spec)
        loader.exec_module(wrapper)
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            shop = home / "shop"
            shop.mkdir()
            (shop / "manager.toml").write_text(
                f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{home}"\n', encoding="utf-8"
            )
            adapter = home / "adapter.ts"
            adapter.touch()
            env = {
                "COS_HARNESS": "pi",
                "COS_ROLE": "initiative-manager",
                "COS_HARNESS_OPTIONS": json.dumps({"model": "shop", "adapter": str(adapter)}),
            }

            def translate(*flags: str) -> list[str]:
                args = [str(CORE / "bin/cos-mcp.py"), "--home", str(shop), *flags]
                config = {"mcpServers": {"cos": {"command": "python3", "args": args}}}
                return wrapper.translate(
                    ["--mcp-config", json.dumps(config)], dict(env), shop, home, home, "shop", {"dropped": []}
                )

            startup = translate()
            self.assertIn("feedback_guide", startup[startup.index("--append-system-prompt") + 1])
            (home / "owner.toml").write_text(
                '[owner]\nname = "Ann"\ncompany = "Acme"\ntimezone = "Etc/UTC"\n', encoding="utf-8"
            )
            cmd = translate()
            prompt = Path(cmd[cmd.index("--append-system-prompt") + 1])
            self.assertIn("Acme", prompt.read_text(encoding="utf-8"))
            self.assertIn("feedback_guide", prompt.read_text(encoding="utf-8"))
            self.assertIn(str(prompt), translate("--agent"))
            self.assertIn("Ann", prompt.read_text(encoding="utf-8"))
            self.assertNotIn("Acme", prompt.read_text(encoding="utf-8"))
