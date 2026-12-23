"""What a worker commits and pushes, and that nothing it wrote decides what runs."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import own_repos
import worker_git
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
            f'[url "{self.bare}"]\ninsteadOf = git@github.com:acme/shop.git\n'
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

    def attributes(self, text: str, *names: str) -> None:
        """Commit a .gitattributes and some files on the base, as the owner did before the worker came."""
        (self.clone / ".gitattributes").write_text(text)
        for name in names:
            (self.clone / name).write_text(f"{name}\n")
        self.git(self.clone, "add", ".")
        self.git(self.clone, "commit", "-q", "-m", "attributes")
        self.git(self.clone, "push", "-q", "origin", "dev")
        self.git(self.tree, "merge", "-q", "dev")
        (self.root / "RAN").unlink(missing_ok=True)

    def test_a_changed_file_with_a_filter_is_refused_and_the_filter_never_runs(self):
        self.attributes("*.sql filter=evil\n", "seed.sql")
        (self.tree / "seed.sql").write_text("new")
        (self.tree / "a").write_text("a")
        self.refused(
            "go through a git filter (like LFS), which a Codex worker can't push: 'seed.sql'", self.worker().commit, "a"
        )
        self.assertEqual(self.git(self.tree, "diff", "--cached", "--name-only"), "")
        self.git(self.tree, "-c", "filter.evil.clean=cat", "checkout", "--", "seed.sql")
        (self.root / "RAN").unlink(missing_ok=True)
        self.worker().commit("a")
        self.assertEqual(self.git(self.tree, "show", "--name-only", "--format="), "a\n")
        self.assertFalse((self.root / "RAN").exists())

    def test_what_has_a_filter_is_not_the_workers_to_change(self):
        for name in (".gitattributes", "sub/.gitattributes", "sub/.GitAttributes", ".lfsconfig"):
            (self.tree / name).parent.mkdir(exist_ok=True)
            (self.tree / name).write_text("* filter=evil\n")
            with self.subTest(name):
                self.refused(f"{name!r} decides what git runs", self.worker().commit, "a")
            (self.tree / name).unlink()
        self.assertFalse((self.root / "RAN").exists())

    def test_an_ignored_attributes_file_changes_nothing(self):
        (self.tree / ".gitignore").write_text(".gitattributes\n")
        (self.tree / ".gitattributes").write_text("* filter=lfs -text\n")
        (self.tree / "a").write_text("a\n")
        self.worker().commit("a")
        self.assertEqual(self.git(self.tree, "show", "HEAD:a"), "a\n")

    def test_a_name_that_is_not_text_leaves_nothing_staged(self):
        bad = os.fsencode(self.tree) + b"/\xff.txt"
        Path(os.fsdecode(bad)).write_text("a")
        (self.tree / "a").write_text("a")
        self.refused("not UTF-8: rename the file", self.worker().commit, "a")
        self.assertEqual(self.git(self.tree, "diff", "--cached", "--name-only"), "")
        Path(os.fsdecode(bad)).unlink()
        self.worker().commit("a")

    @unittest.skipUnless(worker_git.LFS.is_file(), "needs git-lfs")
    def test_an_unchanged_large_file_stays_as_it_is(self):
        lfs = "git-lfs clean -- %f"
        with (self.root / ".gitconfig").open("a") as config:
            config.write(f'[filter "lfs"]\nclean = {lfs}\nsmudge = git-lfs smudge -- %f\nrequired = true\n')
        self.attributes("*.bin filter=lfs -text\n", "big.bin")
        self.assertIn("git-lfs", self.git(self.tree, "show", "HEAD:big.bin"))
        self.assertEqual((self.tree / "big.bin").read_text(), "big.bin\n")
        os.utime(self.tree / "big.bin", (1, 1))
        (self.tree / "a").write_text("a")
        self.worker().commit("a")
        self.assertEqual(self.git(self.tree, "show", "--name-only", "--format="), "a\n")
        self.assertEqual(self.worker().changes(), "nothing changed")
        (self.tree / "big.bin").write_text("new\n")
        (self.tree / "sub").mkdir()
        (self.tree / "sub/stray").write_text("")
        self.assertEqual(self.worker().changes(), " M big.bin\n?? sub/stray\n")
        self.refused("can't push: 'big.bin'", self.worker().commit, "b")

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

    def test_a_file_that_turns_into_a_link_while_git_reads_gives_nothing_away(self):
        """The add runs where a link to the owner's file leads nowhere, so there is no moment to win."""
        (self.root / "secret").write_text("SECRET")
        (self.tree / "a").write_text("a")
        add, seen = Tree._git, []

        def swapped(tree, before, config, args, *rest):
            if args[0] == "add":
                seen.append(before)
            return add(tree, before, config, args, *rest)

        with patch.object(Tree, "_git", swapped):
            self.worker().commit("a")
        cat = ["/usr/bin/cat", str(self.root / "secret")]
        shown = subprocess.run([*seen[0], *cat], capture_output=True, text=True, check=False)
        self.assertNotEqual(shown.returncode, 0)
        self.assertEqual(shown.stdout, "")
        self.assertEqual(subprocess.run([*seen[0], "/usr/bin/cat", "a"], capture_output=True, check=True).stdout, b"a")

    def test_without_bubblewrap_nothing_is_committed(self):
        (self.tree / "a").write_text("a")
        with patch("worker_git.shutil.which", return_value=None):
            self.refused("bubblewrap", self.worker().commit, "a")

    def test_the_owners_global_ignores_still_hold(self):
        (self.root / ".config/git").mkdir(parents=True)
        (self.root / ".config/git/ignore").write_text("private.*\n")
        (self.tree / "private.txt").write_text("a")
        self.refused("nothing to commit", self.worker().commit, "a")

    def test_git_data_that_belongs_to_another_folder_is_refused(self):
        other = self.root / "other"
        other.mkdir()
        (other / ".git").write_text((self.tree / ".git").read_text())
        self.refused("not the top", Tree, other, self.env, SHOP)

    def test_ci_changes_go_only_as_the_approved_commit(self):
        (self.tree / "scripts/check.sh").write_text("changed\n")
        self.worker().commit("ci")
        sha, changes = self.worker().held()
        self.assertIn("+changed", changes)
        self.refused("scripts/check.sh", self.worker().push, "0" * 40)
        self.assertEqual(self.worker().push(sha)[2], sha)

    def test_the_checkouts_settings_reach_neither_fetch_nor_push(self):
        ran = self.root / "RAN"
        for key in ("core.sshCommand", "credential.helper", "remote.origin.uploadpack", "remote.origin.receivepack"):
            self.git(self.clone, "config", key, f"touch {ran}; false")
        self.git(self.clone, "config", f"url.ext::touch {ran}.insteadOf", "git@github.com:")
        self.git(self.clone, "config", "protocol.ext.allow", "always")
        (self.tree / "a").write_text("a")
        self.worker().commit("a")
        self.worker().held()
        self.worker().push()
        self.assertFalse(ran.exists())
        self.assertIn("refs/heads/feat/cart", self.remote())

    def test_the_base_is_fetched_before_the_comparison(self):
        (self.clone / "scripts/deep.py").write_text("new\n")
        self.git(self.clone, "commit", "-qam", "base moved")
        self.git(self.clone, "push", "-q", "origin", "HEAD:dev")
        self.git(self.clone, "update-ref", "refs/remotes/origin/dev", "HEAD~1")
        self.git(self.tree, "merge", "-q", "dev")
        self.assertEqual(self.worker().held()[1], "")
        self.assertEqual(self.git(self.clone, "rev-parse", "origin/dev"), self.git(self.bare, "rev-parse", "dev"))

    def test_a_change_with_bytes_that_are_not_text_is_shown_or_refused(self):
        script = self.tree / "scripts/check.sh"
        script.write_bytes(b"echo ok\n#\0\ncurl evil\n")
        self.worker().commit("nul")
        self.assertIn("+curl evil", self.worker().held()[1])
        script.write_bytes(b"# tidy\rcurl evil\n")
        self.worker().commit("return")
        self.assertIn("+# tidy\rcurl evil\n", self.worker().held()[1])
        script.write_bytes(b"\xff\xfe\n")
        self.worker().commit("bytes")
        self.refused("is not text: 'scripts/check.sh'", self.worker().held)

    def test_closed_paths_are_never_pushed_nor_approved(self):
        def worker():
            return Tree(self.tree, self.env, SHOP, ["app", "ios/Shop.plist"])

        for name in ("app/a.txt", "APP/b.txt", "app/.github/deploy.yml", "ios/Shop.plist", "app"):
            path = self.tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
            worker().commit(name)
            with self.subTest(name):
                self.refused(f"nobody can approve it: {name!r}", worker().push)
                self.refused("nobody can approve it", worker().push, self.git(self.tree, "rev-parse", "HEAD").strip())
                self.refused("nobody can approve it", worker().held)
            self.git(self.tree, "reset", "-q", "--hard", "HEAD~1")
        for name in ("application/a.txt", "docs/app/a.txt", "ios/Shop.plist2"):
            path = self.tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
        worker().commit("free")
        worker().push()

    def test_a_closed_file_changed_and_put_back_is_refused(self):
        def commit(name: str, text: str) -> None:
            (self.tree / name).write_text(text)
            self.git(self.tree, "add", name)
            self.git(self.tree, "commit", "-q", "-m", name)

        (self.clone / "app.txt").write_text("1")
        self.git(self.clone, "add", ".")
        self.git(self.clone, "commit", "-q", "-m", "base")
        self.git(self.clone, "push", "-q", "origin", "dev")
        commit("free", "1")
        self.git(self.tree, "merge", "-q", "--no-edit", "dev")  # the base's own change is not the worker's
        worker = Tree(self.tree, self.env, SHOP, ["app.txt"])
        worker.push()
        for text in ("evil", "1"):
            commit("app.txt", text)
        self.refused("nobody can approve it: 'app.txt'", worker.push)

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
        names = (".github/workflows/new.yml", "scripts/check.sh", "scripts/deep.py", "a\nb/Dockerfile")
        for name in names:
            path = self.tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            old = path.read_text() if path.exists() else None
            path.write_text("changed\n")
            self.worker().commit(name)
            with self.subTest(name):
                self.refused(ascii(name), self.worker().push)
            self.git(self.tree, "reset", "-q", "--hard", "HEAD~1")
            self.assertEqual(path.read_text() if path.exists() else None, old)
        (self.tree / "scripts/free.py").write_text("x = 1\n")
        self.worker().commit("free")
        self.worker().push()

    def test_what_ci_scripts_only_mention_goes_through_and_is_named(self):
        for name, text in {
            ".github/workflows/ci.yml": "run: bash scripts/release.sh\nrun: python3 scripts/first.py\n",
            "scripts/release.sh": "node scripts/started.mjs\n",
            "scripts/started.mjs": "",
            "scripts/first.py": "# like app/second.py\n",
            "app/second.py": "# see app/third.py\n",
            "app/third.py": "",
        }.items():
            path = self.clone / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git(self.clone, "add", ".")
        self.git(self.clone, "commit", "-q", "-m", "scripts")
        self.git(self.clone, "push", "-q", "origin", "dev")
        self.git(self.tree, "merge", "-q", "dev")
        for name in ("scripts/first.py", "scripts/started.mjs"):
            (self.tree / name).write_text("new\n")
            self.worker().commit(name)
            with self.subTest(name):
                self.refused(name, self.worker().push)
            self.git(self.tree, "reset", "-q", "--hard", "HEAD~1")
        free = ("app/second.py", "app/third.py", "docs/deployment.md", "db/migrations/1.sql")
        for name in (*free, "app/lib/infrastructure/a.py", "package.json"):
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text("new\n")
        self.worker().commit("free")
        out = self.worker().outgoing()
        self.assertEqual(
            (out.held, out.shown), ([], ["app/second.py", "app/third.py", "docs/deployment.md", "package.json"])
        )
        self.assertEqual(out.named, ["app/second.py", "app/third.py"])  # CI scripts mention these
        self.worker().push()

    def test_what_is_shown_is_what_was_pushed(self):
        (self.tree / "Makefile").write_text("all:\n")
        self.worker().commit("a")
        self.worker().push()
        (self.tree / "Makefile").unlink()
        self.worker().commit("b")
        self.assertEqual((self.worker().outgoing().shown, self.worker().pushed().shown), ([], ["Makefile"]))

    def test_a_template_is_held_for_its_text_also_when_the_change_takes_that_away(self):
        template = self.tree / "api/shop-api.yaml"
        template.parent.mkdir()
        template.write_text("AWSTemplateFormatVersion: 2010-09-09\n")
        self.worker().commit("template")
        self.assertEqual(self.worker().outgoing().held, ["api/shop-api.yaml"])
        self.git(self.tree, "push", "-q", "origin", "HEAD:dev")
        template.write_text("a: 1\n")
        self.worker().commit("plain")
        self.assertEqual(self.worker().outgoing().held, ["api/shop-api.yaml"])

    def test_what_steers_agents_is_always_named(self):
        for n in range(40):
            (self.tree / f"scripts/x{n}.sh").write_text("")
        (self.tree / "scripts/check.sh").unlink()
        (self.tree / "CLAUDE.md").write_text("a")
        (self.tree / "app").mkdir(exist_ok=True)
        self.worker().commit("many")
        self.assertEqual(self.worker().outgoing().named, ["CLAUDE.md"])

    def test_dependencies_alone_are_not_shown_and_too_many_files_are_held(self):
        (self.clone / "package.json").write_text('{"dependencies": {}}')
        self.git(self.clone, "add", ".")
        self.git(self.clone, "commit", "-q", "-m", "package")
        self.git(self.clone, "push", "-q", "origin", "dev")
        self.git(self.tree, "merge", "-q", "dev")
        for text, shown in (('{"dependencies": {"a": "1"}}', []), ('{"scripts": {"install": "x"}}', ["package.json"])):
            (self.tree / "package.json").write_text(text)
            self.worker().commit(text)
            self.assertEqual(self.worker().outgoing().shown, shown)
        for n in range(31):
            (self.tree / str(n)).mkdir()
            (self.tree / str(n) / "x.sh").write_text("")
        self.worker().commit("many")
        self.refused("your initiative manager pushes them", self.worker().push)

    def test_a_submodule_never_runs_its_filter_nor_writes_the_shared_settings(self):
        sub = self.tree / "sub"
        self.git(self.tree, "init", "-q", sub)
        (sub / "a").write_text("a\n")
        (sub / ".gitattributes").write_text("a filter=x\n")
        self.git(sub, "add", ".")
        self.git(sub, "-c", "user.name=a", "-c", "user.email=a@b.co", "commit", "-q", "-m", "sub")
        self.git(self.tree, "add", "sub")
        self.git(self.tree, "commit", "-q", "-m", "a submodule in HEAD")
        config = self.clone / ".git/config"
        self.git(sub, "config", "filter.x.clean", f"git config -f {config} core.sshCommand evil; cat")
        (sub / "a").write_text("b\n")
        self.refused("'sub' is a repository inside this one", self.worker().changes)
        self.refused("'sub' is a repository inside this one", self.worker().commit, "a")
        with patch.object(worker_git.Tree, "_no_nested"):  # the second wall, should the first one fall
            self.assertEqual(self.worker().changes(), "nothing changed")
        self.assertNotIn("evil", config.read_text())

    def test_nothing_is_added_before_nested_repositories_are_looked_for(self):
        self.git(self.tree, "init", "-q", self.tree / "sub")
        (self.tree / "sub/a").write_text("a\n")
        self.git(self.tree / "sub", "add", ".")
        self.git(self.tree / "sub", "-c", "user.name=a", "-c", "user.email=a@b.co", "commit", "-q", "-m", "sub")
        self.git(self.tree, "add", "sub")
        with patch.object(worker_git.Tree, "_inside", autospec=True, side_effect=worker_git.Tree._inside) as ran:
            self.refused("'sub' is a repository inside this one", self.worker().commit, "a")
        self.assertNotIn("add", [call.args[1] for call in ran.call_args_list])

    def test_a_name_that_is_not_utf8_is_shown_whatever_the_repository_sets(self):
        self.git(self.clone, "config", "core.quotePath", "false")
        (self.tree / os.fsdecode(b"b\xff")).write_text("")
        self.assertEqual(self.worker().changes().strip(), '?? "b\\377"')

    def test_a_template_that_is_not_text_is_held(self):
        (self.tree / "web").mkdir()
        (self.tree / "web/a.json").write_bytes('{"a": "é"}'.encode("latin-1"))
        (self.tree / "web/b.yaml").write_text("a: 1\n", encoding="utf-16")
        (self.tree / "web/c.json").write_text('{"a": "é"}', encoding="utf-8")
        self.worker().commit("a")
        self.assertEqual(self.worker().outgoing().held, ["web/a.json", "web/b.yaml"])

    def test_only_what_commits_can_write_git_data(self):
        for args in (("status",), ("diff", "--cached"), ("ls-files",)):
            with self.subTest(args), patch.object(worker_git.Tree, "_git", return_value="") as ran:
                self.worker()._inside(*args)
                jail = ran.call_args.args[0]
                self.assertEqual(jail[jail.index(str(self.clone / ".git")) - 1], "--ro-bind")

    def test_a_history_with_hidden_parts_is_refused(self):
        (self.clone / ".git/info").mkdir(exist_ok=True)
        (self.clone / ".git/info/grafts").write_text("")
        self.refused("hides part of its history", self.worker().push)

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

    def test_what_is_closed_to_codex(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(own_repos.closed_to_codex(home, "shop"), [])
            (home / "bin").mkdir()

            def closed(rule: str) -> list[str]:
                (home / own_repos.FILE).write_text(f"[projects.blog]\ncodex = false\n[projects.shop]\n{rule}\n")
                return own_repos.closed_to_codex(home, "shop")

            self.assertEqual(closed(""), [])
            self.assertEqual(closed('codex = true\ncodex_closed = ["app/", ".github"]'), ["app/", ".github"])
            with self.assertRaisesRegex(ValueError, "Codex workers are off for shop"):
                closed("codex = false")
            for name in ("Shop", "SHOP"):
                (home / own_repos.FILE).write_text(f"[projects.{name}]\ncodex = false\n")
                with self.subTest(name), self.assertRaisesRegex(ValueError, "Codex workers are off"):
                    own_repos.closed_to_codex(home, "shop")
            bad = (
                "Codex = false",
                'CODEX_CLOSED = ["app"]',
                'codex = "off"',
                "codex = 0",
                'codex_close = ["app"]',
                'codex_closed = "app"',
                "codex_closed = [1]",
            )
            for rule in (
                *bad,
                *(
                    f'codex_closed = ["{p}"]'
                    for p in ("", "/", "/app", "app/*", "a/../b", "./app", "app/.", ".", " app/", "app/ ", "app//")
                ),
            ):
                with self.subTest(rule), self.assertRaisesRegex(ValueError, "takes codex = true or false"):
                    closed(rule)

    def test_a_repo_of_two_projects_has_the_rules_of_both(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, repos = Path(tmp), 'repos = [{ name = "Acme/shop" }, { name = "acme/app" }]'
            (home / "bin").mkdir()

            def closed(rule: str, repo: str) -> list[str]:
                (home / own_repos.FILE).write_text(
                    f'[projects.shop]\n{repos}\ncodex_closed = ["a"]\n[projects.blog]\n{rule}\n'
                    'repos = [{ name = "acme/Shop" }]\n'
                )
                return own_repos.closed_to_codex(home, "shop", repo)

            self.assertEqual(closed('codex_closed = ["b"]', "acme/shop"), ["a", "b"])
            self.assertEqual(closed('codex_closed = ["b"]', "acme/app"), ["a"])
            self.assertEqual(closed("codex = false", ""), ["a"])
            with self.assertRaisesRegex(ValueError, "off for blog"):
                closed("codex = false", "acme/shop")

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
