"""A held push from end to end: a worker's hub refuses it, its manager's hub shows it and pushes it."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import test_cos_mcp
from hubtools import worker_repo


class HeldPush(test_cos_mcp.Base):
    def git(self, *args: object) -> str:
        return subprocess.run(["git", *map(str, args)], check=True, capture_output=True, text=True).stdout

    def test_its_manager_pushes_what_was_held(self):
        tree, bare, gh = self.home / "tree", self.home / "shop.git", self.home / "bin/gh"
        gh.parent.mkdir(exist_ok=True)
        gh.write_text("#!/bin/sh\necho '[]'\n")
        gh.chmod(0o755)
        (self.home / "bin/projects.toml").write_text(
            '[projects.shop]\nrepos = [{ name = "acme/shop", bases = ["dev"] }]\n'
        )
        (self.home / ".gitconfig").write_text(
            f'[user]\nname = a\nemail = a@b.co\n[url "{bare}"]\ninsteadOf = git@github.com:acme/shop.git\n'
        )
        env = {"HOME": str(self.home), "PATH": f"{gh.parent}:{os.environ['PATH']}", worker_repo.FOLDER: str(tree)}
        with patch.dict(os.environ, env):
            self.git("init", "-q", "--bare", bare)
            self.git("init", "-q", "-b", "dev", tree)
            self.git("-C", tree, "remote", "add", "origin", "git@github.com:acme/shop.git")
            self.git("-C", tree, "commit", "-q", "--allow-empty", "-m", "base")
            self.git("-C", tree, "push", "-q", "origin", "dev")
            self.git("-C", tree, "switch", "-q", "-c", "feat/cart")
            (tree / "Dockerfile").write_text("FROM shop\n")
            worker = self.hub(self.home, "t9", agent=True, channel=False)
            worker.initiative = "shop"
            worker.call("commit", {"message": "image"})
            with self.assertRaisesRegex(test_cos_mcp.cos_mcp.Refused, "your initiative manager pushes them"):
                worker.call("push", {})
            manager = self.hub(self.shop, "t2")
            said = manager.call("push_worker", {"worker": "t9"})
            self.assertIn("+FROM shop", said)
            sha = re.search(r"approve = (\w{40})", said).group(1)
            self.assertIn("pushed", manager.call("push_worker", {"worker": "t9", "approve": sha}))
            self.assertEqual(self.git("--git-dir", bare, "rev-parse", "feat/cart").strip(), sha)


if __name__ == "__main__":
    unittest.main()
