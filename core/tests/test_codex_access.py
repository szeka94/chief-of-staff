"""What a Codex worker's commit touches is open, and what would reach further is not."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import codex_access

ENV = {
    "PATH": os.environ["PATH"],
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_AUTHOR_NAME": "a",
    "GIT_AUTHOR_EMAIL": "a@example.com",
    "GIT_COMMITTER_NAME": "a",
    "GIT_COMMITTER_EMAIL": "a@example.com",
}


def git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), *args], env=ENV, check=True, capture_output=True)


class CodexAccess(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.notes, self.clone, self.tree = self.root / "notes", self.root / "clone", self.root / "tree"
        self.notes.mkdir()
        self.clone.mkdir()
        self.dot = self.clone / ".git"
        git(self.clone, "init", "-q", "-b", "main")
        git(self.clone, "commit", "-q", "--allow-empty", "-m", "first")
        git(self.clone, "worktree", "add", "-q", str(self.tree), "-b", "feat/cart")

    def beyond_reports(self, folder: Path) -> list[Path]:
        first, *rest = [path for path, rule in self.rules(folder).items() if rule == "write"]
        self.assertEqual(first, self.notes / "reports")
        self.assertTrue(first.is_dir())
        return rest

    def rules(self, folder: Path) -> dict[Path, str]:
        _, profile, _, default, *_ = codex_access.permissions(self.notes, folder)
        self.assertEqual(default, 'default_permissions="cos-worker"')
        table = profile.partition("filesystem={")[2].removesuffix("}}")
        return {Path(json.loads(p)): json.loads(r) for p, r in (e.rsplit("=", 1) for e in table.split(","))}

    def test_a_commit_writes_only_in_the_opened_folders(self):
        git(self.clone, "pack-refs", "--all")
        opened = self.beyond_reports(self.tree)
        before = {p: p.stat().st_mtime_ns for p in self.dot.rglob("*") if p.is_file()}
        (self.tree / "a").write_text("a")
        git(self.tree, "add", "a")
        git(self.tree, "commit", "-q", "-m", "second")
        changed = [p for p in self.dot.rglob("*") if p.is_file() and before.get(p) != p.stat().st_mtime_ns]
        self.assertIn(self.dot / "refs/heads/feat/cart", changed)
        for path in changed:
            self.assertTrue(any(folder in path.parents for folder in opened), path)

    def test_hooks_config_and_other_branches_stay_closed(self):
        git(self.clone, "branch", "fix/till")
        opened = self.beyond_reports(self.tree)
        closed = (
            "hooks/pre-commit",
            "config",
            "HEAD",
            "index",
            "packed-refs",
            "refs/heads/main",
            "refs/heads/fix/till",
        )
        for name in closed:
            self.assertFalse(any(folder in (self.dot / name).parents for folder in opened), name)

    def test_what_tells_git_where_to_look_is_read_only(self):
        locked = {path for path, rule in self.rules(self.tree).items() if rule == "read"}
        data = self.dot / "worktrees/tree"
        pointers = {data / "commondir", data / "gitdir", data / "config.worktree"}
        self.assertEqual(locked, pointers | {self.dot / "objects/info"})
        self.assertNotIn("read", self.rules(self.clone).values())

    def test_a_commit_does_not_record_resolutions_in_the_closed_clone(self):
        setting = 'shell_environment_policy.set.GIT_CONFIG_KEY_0="rerere.enabled"'
        self.assertIn(setting, codex_access.permissions(self.notes, self.tree))
        self.assertNotIn(setting, codex_access.permissions(self.notes, self.clone))

    def test_nothing_of_git_is_opened_without_a_grouped_branch(self):
        self.assertEqual(self.beyond_reports(self.clone), [])
        self.assertEqual(self.beyond_reports(self.notes), [])
        git(self.tree, "switch", "-q", "-c", "cart")
        self.assertEqual(self.beyond_reports(self.tree), [])
        git(self.tree, "switch", "-q", "--detach")
        self.assertEqual(self.beyond_reports(self.tree), [])

    def test_git_data_a_worker_rewrote_opens_nothing_more(self):
        head = self.dot / "worktrees/tree/HEAD"
        (self.dot / "refs/heads/feat/out").symlink_to(self.dot / "hooks")
        for branch in ("../../hooks/x", "feat/../../../hooks/x", f"/{self.root}/x", "feat/out/x"):
            head.write_text(f"ref: refs/heads/{branch}\n")
            with self.subTest(branch):
                self.assertEqual(self.beyond_reports(self.tree), [])


if __name__ == "__main__":
    unittest.main()
