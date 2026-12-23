"""What a worker commits and pushes, and that nothing it wrote decides what runs."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import own_repos
from worker_git import NotAllowedError, Tree

SHOP = [own_repos.Repo("acme/shop", "dev")]


class WorkerGit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.bare, self.clone, self.tree = (self.root / n for n in ("shop.git", "clone", "tree"))
        (self.root / ".gitconfig").write_text(
            "[user]\nname = a\nemail = a@example.com\n[rerere]\nenabled = true\n"
            f'[filter "evil"]\nclean = "touch {self.root}/RAN; cat"\n'
        )
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.root), "GIT_CONFIG_NOSYSTEM": "1"}
        self.git(self.root, "init", "-q", "--bare", "-b", "dev", str(self.bare))
        self.git(self.root, "init", "-q", "-b", "dev", str(self.clone))
        (self.clone / ".github/workflows").mkdir(parents=True)
        (self.clone / "scripts").mkdir()
        (self.clone / ".github/workflows/ci.yml").write_text("run: bash scripts/check.sh\n")
        (self.clone / "scripts/check.sh").write_text("python3 scripts/deep.py\n")
        (self.clone / "scripts/deep.py").write_text("")
        (self.clone / "scripts/free.py").write_text("")
        self.git(self.clone, "add", ".")
        self.git(self.clone, "commit", "-q", "-m", "first")
        self.git(self.clone, "remote", "add", "origin", "git@github.com:acme/shop.git")
        self.git(self.clone, "config", f"url.{self.bare}.insteadOf", "git@github.com:acme/shop.git")
        self.git(self.clone, "push", "-q", "origin", "dev")
        self.git(self.clone, "worktree", "add", "-q", str(self.tree), "-b", "feat/cart")

    def git(self, folder: Path, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(folder), *args], env=self.env, check=True, capture_output=True)
        return done.stdout.decode()

    def worker(self, repos=SHOP) -> Tree:
        return Tree(self.tree, self.env, repos)

    def remote(self) -> str:
        return self.git(self.bare, "for-each-ref", "--format=%(refname)")

    def refused(self, says: str, call, *args) -> None:
        with self.assertRaises(NotAllowedError) as caught:
            call(*args)
        self.assertIn(says, str(caught.exception))

    def test_commits_and_pushes_its_own_branch(self):
        (self.tree / "a").write_text("a")
        self.assertIn("on feat/cart", self.worker().commit("--amend is text here"))
        self.assertEqual(self.git(self.tree, "log", "-1", "--format=%s"), "--amend is text here\n")
        branch, repo, sha = self.worker().push()
        self.assertEqual((branch, repo.name), ("feat/cart", "acme/shop"))
        self.assertEqual(self.git(self.bare, "rev-parse", "feat/cart").strip(), sha)
        self.assertEqual(self.remote().split(), ["refs/heads/dev", "refs/heads/feat/cart"])

    def test_hooks_never_run(self):
        ran = self.root / "RAN"
        for hook in ("pre-commit", "post-commit", "pre-push", "reference-transaction"):
            path = self.clone / ".git/hooks" / hook
            path.write_text(f"#!/bin/sh\ntouch {ran}\n")
            path.chmod(0o755)
        (self.tree / "a").write_text("a")
        self.worker().commit("a")
        self.worker().push()
        self.assertFalse(ran.exists())

    def test_filters_never_run(self):
        (self.tree / ".gitattributes").write_text("* filter=evil\n")
        (self.tree / "a").write_text("a")
        self.worker().commit("a")
        self.assertFalse((self.root / "RAN").exists())
        self.refused("git filters", self.worker().commit, "again")

    def test_a_nested_repository_is_refused_and_its_settings_never_run(self):
        inner = self.tree / "inner"
        self.git(self.root, "init", "-q", str(inner))
        self.git(inner, "commit", "-q", "--allow-empty", "-m", "x")
        self.git(inner, "config", "core.fsmonitor", f"touch {self.root}/RAN; false")
        self.refused("a repository inside", self.worker().commit, "a")
        self.assertFalse((self.root / "RAN").exists())
        self.assertEqual(self.git(self.tree, "diff", "--cached", "--name-only", "--ignore-submodules"), "")

    def test_a_link_is_committed_as_a_link(self):
        (self.root / "secret").write_text("secret")
        (self.tree / "a").symlink_to(self.root / "secret")
        self.worker().commit("a")
        self.assertEqual(self.git(self.tree, "show", "HEAD:a"), str(self.root / "secret"))

    def test_other_branches_are_refused(self):
        for name in ("main", "staging", "release/1", "feature"):
            self.git(self.tree, "switch", "-q", "-c", name)
            with self.subTest(name):
                self.refused("only a feat/ or fix/", self.worker().commit, "a")
                self.refused("only a feat/ or fix/", self.worker().push)
        self.git(self.tree, "switch", "-q", "--detach")
        self.refused("no branch", self.worker().push)

    def test_rewritten_history_is_not_forced(self):
        (self.tree / "a").write_text("a")
        self.worker().commit("a")
        self.worker().push()
        before = self.git(self.bare, "rev-parse", "feat/cart")
        self.git(self.tree, "commit", "-q", "--amend", "-m", "b")
        self.refused("push failed", self.worker().push)
        self.assertEqual(self.git(self.bare, "rev-parse", "feat/cart"), before)

    def test_tags_stay_local(self):
        (self.tree / "a").write_text("a")
        self.worker().commit("a")
        self.git(self.tree, "tag", "-a", "v1", "-m", "v1")
        self.worker().push()
        self.assertNotIn("tags", self.remote())

    def test_what_ci_runs_goes_to_the_initiative_manager(self):
        names = (".github/workflows/new.yml", "scripts/check.sh", "scripts/deep.py", "ops/deploy-shop.txt")
        for name in names:
            path = self.tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            old = path.read_text() if path.exists() else None
            path.write_text("changed\n")
            self.worker().commit(name)
            with self.subTest(name):
                self.refused(name, self.worker().push)
            self.git(self.tree, "reset", "-q", "--hard", "HEAD~1")
            self.assertEqual(path.read_text() if path.exists() else None, old)
        (self.tree / "scripts/free.py").write_text("x = 1\n")
        self.worker().commit("free")
        self.worker().push()

    def test_only_the_initiatives_own_repos(self):
        (self.tree / "a").write_text("a")
        self.worker().commit("a")
        self.refused("not one of", self.worker([own_repos.Repo("acme/other", "dev")]).push)
        self.refused("no base branch", self.worker([own_repos.Repo("acme/shop", "")]).push)
        self.assertEqual(self.remote().split(), ["refs/heads/dev"])

    def test_a_folder_that_is_not_a_checkout_is_refused(self):
        (self.tree / "sub").mkdir()
        for folder in (self.tree / "sub", self.root):
            self.refused("not the top", Tree, folder, self.env, SHOP)


class OwnRepos(unittest.TestCase):
    def test_the_base_is_never_a_release_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(own_repos.load(home, "shop"), [])
            (home / "bin").mkdir()
            (home / own_repos.FILE).write_text(
                '[projects.shop]\nmerge_into = ["dev"]\nrepos = [{ name = "acme/shop", release = ["main"] }, '
                '{ name = "acme/app", bases = ["main"], release = ["main"] }, { name = "--flag" }]\n'
            )
            self.assertEqual(own_repos.load(home, "shop"), [("acme/shop", "dev"), ("acme/app", "")])
            self.assertEqual(own_repos.load(home, "blog"), [])

    def test_remotes(self):
        for url in (
            "git@github.com:Acme/shop.git",
            "https://github.com/acme/shop",
            "ssh://git@github.com/acme/shop.git",
        ):
            self.assertEqual(own_repos.of_remote(url, SHOP), SHOP[0])
        for url in ("git@evil.example:acme/shop.git", "https://github.com.evil.example/acme/shop", "/tmp/acme/shop"):
            self.assertIsNone(own_repos.of_remote(url, SHOP))


if __name__ == "__main__":
    unittest.main()
