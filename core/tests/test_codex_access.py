"""What a Codex worker's commit touches is open, and what would reach further is not."""

from __future__ import annotations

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
        first, *rest = codex_access.folders(self.notes, folder)
        self.assertEqual(first, self.notes / "reports")
        self.assertTrue(first.is_dir())
        return rest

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
