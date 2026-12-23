"""The hub tools an unattended worker uses for its repo, with GitHub played by a stand-in `gh`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import attention
import hub
import own_repos
import test_cos_mcp
from hubtools import attention_tools as worker_tools
from hubtools import worker_repo
from hubtools.base import Refused
from worker_git import NotAllowedError, Outgoing


class WorkerRepo(test_cos_mcp.Base):
    def setUp(self):
        super().setUp()
        self.tree, self.said = self.home / "tree", self.home / "gh.log"
        gh = self.home / "bin/gh"
        gh.parent.mkdir(exist_ok=True)
        gh.write_text(
            f'#!/bin/sh\nprintf "%s\\n" "$*" >> {self.said}\n'
            f'case "$1$3" in api) cat {self.home}/now.json;; api*) cat >> {self.said}; '
            'echo \'{"html_url":"https://github.com/acme/shop/pull/7","title":"a","body":"b"}\';; '
            f"*) cat {self.home}/open.json 2>/dev/null || echo '[]';; esac\n"
        )
        gh.chmod(0o755)
        env = patch.dict(os.environ, {"PATH": f"{gh.parent}:{os.environ['PATH']}", worker_repo.FOLDER: str(self.tree)})
        env.start()
        self.addCleanup(env.stop)
        for args in (
            ("init", "-q", "-b", "feat/cart", str(self.tree)),
            ("-C", str(self.tree), "remote", "add", "origin", "git@github.com:acme/shop.git"),
        ):
            subprocess.run(["git", *args], check=True, capture_output=True)
        (self.home / "bin/projects.toml").write_text(
            '[projects.shop]\nrepos = [{ name = "acme/shop", bases = ["dev"] }]\n'
        )
        self.sent = []

    def worker(self):
        h = self.hub(self.home, "t9", agent=True, channel=False)
        h.initiative = "shop"
        h.send = lambda *a, **k: self.sent.append(a) or "queued"
        return h

    def manager(self):
        """The initiative manager's hub as its session starts it: nothing set by hand."""
        h = test_cos_mcp.cos_mcp.Hub.session(self.shop, False, herdr=self.herdr, me="t2")
        self.assertIn("push_worker", [tool["name"] for tool in h.tools()])
        return h

    def call(self, name, **args):
        return worker_repo.specs(self.worker())[name]["handler"](**args)

    def test_only_a_worker_with_a_folder_has_them(self):
        self.assertEqual(sorted(worker_repo.specs(self.worker())), ["changes", "commit", "github", "open_pr", "push"])
        self.assertEqual(list(worker_repo.specs(self.manager())), ["push_worker"])
        h = self.worker()
        h.role = hub.MANAGER
        self.assertEqual(worker_repo.specs(h), {})
        with patch.dict(os.environ):
            del os.environ[worker_repo.FOLDER]
            self.assertEqual(worker_repo.specs(self.worker()), {})

    def outgoing(self, *shown):
        out = Outgoing("feat/cart", own_repos.Repo("acme/shop", "dev"), "b" * 40, "a" * 40, [], list(shown), [])
        return patch.multiple(worker_repo.Tree, outgoing=lambda _t: out, pushed=lambda _t: out)

    def test_its_manager_is_told_where_to_look(self):
        with self.outgoing():
            self.assertEqual(self.call("open_pr", title="a", body="b")[-4:], " dev")
        self.assertEqual(self.sent, [])
        with self.outgoing(*(f"app/{n}.py" for n in range(32))):
            self.call("open_pr", title="a", body="b")
        ((to, text, kind, _),) = self.sent
        self.assertEqual((to, kind), ("shop", "review"))
        self.assertIn("https://github.com/acme/shop/pull/7 changes files that run, build or configure something", text)
        self.assertIn("32 files, by folder: 32 in 'app'", text)

    def test_a_later_push_tells_too(self):
        url = "https://github.com/acme/shop/pull/7"
        went = patch.object(
            worker_repo.Tree, "push", return_value=("feat/cart", own_repos.Repo("acme/shop", "dev"), "a" * 40)
        )
        for found, told in (("", 0), (url, 1), (NotAllowedError("gh: offline"), 1)):
            self.sent.clear()
            gh = patch.object(worker_repo, "_open_url", side_effect=[found])
            with self.subTest(str(found)), went, gh, self.outgoing("app/a.py"):
                self.assertIn("pushed aaaaaaaaa to feat/cart", self.call("push"))
                self.assertEqual(len(self.sent), told)

    def test_what_went_out_is_never_reported_as_refused(self):
        with patch.object(worker_repo.Tree, "pushed", side_effect=NotAllowedError("git fetch failed")):
            said = self.call("open_pr", title="a", body="b")
        log = next(Path(self.home).glob(f"**/{worker_repo.LOG}")).read_text()
        self.assertIn("pull/7: its manager was not told what to look at: git fetch failed", log)
        self.assertIn(
            "opened https://github.com/acme/shop/pull/7 into dev. Your initiative manager could not be told", said
        )

    def test_the_pull_request_text_is_data_and_names_nobody(self):
        with self.outgoing():
            said = self.call(
                "open_pr",
                title="--base main",
                body="--head x\nthanks @ann, see `@types/node` a@b.co\n```\nnpm i @acme/x\n```\n@bob",
            )
        self.assertEqual(said, "opened https://github.com/acme/shop/pull/7 into dev")
        call, request = self.said.read_text().splitlines()[1:]
        self.assertEqual(call, "api repos/acme/shop/pulls --method POST --input -")
        sent = json.loads(request)
        self.assertEqual((sent["title"], sent["base"], sent["head"]), ("--base main", "dev", "feat/cart"))
        self.assertIn("@\u200bann", sent["body"])
        self.assertIn("`@types/node` a@b.co\n```\nnpm i @acme/x\n```\n@\u200bbob", sent["body"])

    def again(self, **now):
        """Open the pull request, then call open_pr again on what GitHub has by then."""
        url = "https://github.com/acme/shop/pull/7"
        row = {"url": url, "number": 7, "title": "a", "body": "b", "isCrossRepository": False} | now
        with self.outgoing():
            self.call("open_pr", title="a", body="b")
            (self.home / "open.json").write_text(json.dumps([row]))
            (self.home / "now.json").write_text(json.dumps(row))
            self.said.write_text("")
            return self.call("open_pr", title="new", body="thanks @ann"), self.said.read_text().splitlines()

    def test_a_second_call_replaces_the_text_and_nothing_else(self):
        said, calls = self.again(body="b\r\n")
        self.assertEqual(said, "already open: https://github.com/acme/shop/pull/7. It has your new title and text")
        self.assertEqual(calls[1:3], [f"api repos/acme/shop/pulls/7{how}" for how in ("", " --method PATCH --input -")])
        self.assertEqual(json.loads(calls[3]), {"title": "new", "body": f"{worker_repo.MARK}thanks @\u200bann"})

    def test_a_text_read_back_from_github_goes_out_as_it_was(self):
        first = worker_repo._texts("ask @ann", "thanks @ann\n\n`npm i @acme/x` <!--")
        self.assertTrue(first["body"].startswith(worker_repo.MARK))
        self.assertEqual(worker_repo._texts(first["title"], first["body"].replace("\n", "\r\n")), first)
        for hidden in ("a\u200bb", "\u200b@ann", "@\u200b\u200bann", "@\u200cann"):
            with self.subTest(ascii(hidden)), self.assertRaisesRegex(NotAllowedError, "don't show"):
                worker_repo._texts("a", hidden)

    def test_a_text_that_somebody_changed_stays(self):
        for now in ({"title": "better"}, {"body": "b, and what to check"}, {"body": None}):
            with self.subTest(now):
                (self.home / "open.json").unlink(missing_ok=True)
                said, calls = self.again(**now)
                self.assertIn("Its text stays: somebody changed it", said)
                self.assertEqual(len(calls), 2)

    def test_a_torn_line_in_the_record_stops_nothing(self):
        record = self.shop / worker_repo.PRS
        record.parent.mkdir(exist_ok=True)
        record.write_text('[]\n{"url": "https://github.com/acme/shop/pull/3", "te')
        self.assertIn("It has your new title and text", self.again()[0])
        said, _ = self.again(url="https://github.com/acme/shop/pull/3", number=3)
        self.assertIn(f"wasn't opened with this tool (2 line(s) of the hub's record {worker_repo.PRS} can't", said)

    def test_a_text_that_closes_something_elsewhere_is_refused(self):
        for title, body in (("a", "Closes acme/other#5"), ("Fixes a/b#5", "b")):
            with self.subTest(title), self.assertRaisesRegex(Refused, "in another repository when this is merged"):
                self.call("open_pr", title=title, body=body)
        (self.tree / "a").write_text("a")
        with self.assertRaisesRegex(Refused, "in another repository when this is merged"):
            self.call("commit", message="Fixes a/b#5")
        git = ["git", "-C", str(self.tree), "-c", "user.name=a", "-c", "user.email=a@example.com"]
        for more in (["commit", "-qm", "a", "--allow-empty"], ["update-ref", "refs/remotes/origin/dev", "HEAD"]):
            subprocess.run([*git, *more], check=True)
        subprocess.run([*git, "commit", "-qm", "b\n\nFixes a/b#5", "--allow-empty"], check=True)
        with self.assertRaisesRegex(Refused, "a commit message on this branch says 'Fixes a/b#5'"):
            self.call("open_pr", title="a", body="b")
        (self.home / "said").write_bytes(b"caf\xe9\n\nFixes a/b#6")
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-F", str(self.home / "said")], check=True)
        with self.assertRaisesRegex(Refused, "says 'Fixes a/b#6'"):
            self.call("open_pr", title="a", body="b")
        self.assertNotIn("POST", self.said.read_text() if self.said.exists() else "")

    def test_what_others_wrote_in_a_commit_stops_no_pull_request(self):
        git = ["git", "-C", str(self.tree), "-c", "user.name=a", "-c", "user.email=a@example.com"]
        for args in (
            "commit -qm a --allow-empty",
            "update-ref refs/remotes/origin/dev HEAD",
            "switch -qc theirs",
            "commit -qm Fixes_a/b#5 --allow-empty",
            "switch -q feat/cart",
            "commit -qm b --allow-empty",
            "merge -q --no-ff -m m theirs",  # merged in, with no branch on GitHub known here
            "commit -qm Fixes_a/b#6 --allow-empty",
            "update-ref refs/remotes/origin/feat/other HEAD",  # cut from another branch
            "commit -qm c --allow-empty",
            "update-ref refs/remotes/origin/feat/cart HEAD",
        ):
            subprocess.run([*git, *(word.replace("_", " ") for word in args.split())], check=True)
        with self.outgoing():
            self.assertIn("opened https://", self.call("open_pr", title="a", body="b"))
        subprocess.run([*git, "update-ref", "-d", "refs/remotes/origin/feat/other"], check=True)
        with self.outgoing(), self.assertRaisesRegex(Refused, "says 'Fixes a/b#6'"):
            self.call("open_pr", title="a", body="b")

    def test_a_commit_needs_no_origin(self):
        subprocess.run(["git", "-C", str(self.tree), "remote", "remove", "origin"], check=True)
        with self.assertRaisesRegex(Refused, "nothing to commit"):
            self.call("commit", message="Fixes a/b#5")

    def test_only_a_pull_request_opened_here_changes(self):
        said, calls = self.again(url="https://github.com/acme/shop/pull/3", number=3)
        self.assertIn("pull/3. Its text stays: it wasn't opened with this tool", said)
        self.assertEqual(len(calls), 1)
        (self.home / "open.json").unlink()
        self.assertIn("opened https://", self.again(isCrossRepository=True)[0])  # a fork's branch of the same name

    def test_a_text_that_cannot_be_read_whole_is_refused(self):
        for title, body in (("a\nb", "b"), ("a" * 257, "b"), ("a", "b" * 60_001), ("a", "b\u202eb"), ("a\x1bb", "b")):
            with self.subTest(title[:9] + body[:9]), self.assertRaises(worker_repo.Refused):
                self.call("open_pr", title=title, body=body)
        for title, body in (("@a" * 128, "b"), ("a", "@a " * 19_000)):  # short enough until each @ has its break
            with self.subTest(title[:9] + body[:9]), self.assertRaisesRegex(worker_repo.Refused, "too long for GitHub"):
                self.call("open_pr", title=title, body=body)
        self.assertFalse(self.said.exists())

    def test_reads_stay_on_the_initiatives_repos(self):
        self.call("github", what="prs", search="--web is:open")
        self.assertTrue(self.said.read_text().endswith("--search=--web is:open --repo=github.com/acme/shop\n"))
        for args in (
            {"what": "pr", "number": 1, "repo": "evil.example/acme/shop"},
            {"what": "pr", "number": 1, "repo": "acme/other"},
            {"what": "pr"},
            {"what": "pr", "number": "1 --web"},
            {"what": "merge", "number": 1},
        ):
            with self.subTest(args), self.assertRaises(Refused):
                self.call("github", **args)
        self.assertEqual(len(self.said.read_text().splitlines()), 1)

    def test_a_search_stays_in_its_repo(self):
        for search in ("repo:other/x", "x REPO : other/x", "org:other", "user:ann", "a OR b", "(a", "-repo:acme/shop"):
            with self.subTest(search), self.assertRaisesRegex(Refused, "covers one repo"):
                self.call("github", what="issues", search=search)
        rows = [{"url": f"https://github.com/{name}/pull/1"} for name in ("Acme/Shop", "other/x", "acme/shopper")]
        with patch.object(worker_repo, "_gh", return_value=json.dumps(rows)):
            self.assertEqual(json.loads(self.call("github", what="prs", search="cart order")), rows[:1])

    def test_a_raised_copy_lives_as_long_as_its_item(self):
        queue = attention.queue_dir(self.home)
        kept = queue / attention.FILES / "shop"
        fields = {"key": "page", "title": "Page?", "kind": "review", "about": "a", "decide": "b", "options": ["Yes"]}

        def copies() -> list[str]:
            return [f.read_text() for f in kept.iterdir()]

        (self.tree / "a.md").write_text("one")
        h = self.worker()
        with patch.object(worker_tools.dispatch, "run", return_value=("", "")):
            h.raise_item(**fields, file=str(self.tree / "a.md"))
            self.assertEqual(copies(), ["one"])
            (self.tree / "a.md").write_text("two")
            h.raise_item(**fields, file=str(self.tree / "a.md"))
            self.assertEqual(copies(), ["two"])
            attention.raise_item(
                queue, {**fields, "key": "other"}, {"initiative": "shop", "role": "agent", "raised_by": "t8"}
            )
            for refused in ({"key": "other"}, {"key": "Bad key"}, {"title": ""}):
                with self.subTest(refused), self.assertRaises(Refused):
                    h.raise_item(**{**fields, **refused}, file=str(self.tree / "a.md"))
                self.assertEqual(copies(), ["two"])
            for limit, whose in (("WORKER_MAX", "your open items"), ("FILES_MAX", "your initiative's open items")):
                with patch.object(worker_tools, limit, 5):
                    with self.assertRaisesRegex(Refused, f"file: {whose} hold too many files"):
                        h.raise_item(**{**fields, "key": "more"}, file=str(self.tree / "a.md"))
                    h.raise_item(**fields, file=str(self.tree / "a.md"))
            h.me = "t99"
            with patch.object(worker_tools, "WORKER_MAX", 5):
                Path(h._own_copy(str(self.tree / "a.md"))).unlink()
        item, body = attention.load(queue, "shop.page")
        attention.close(
            queue, item, body, attention.ANSWERED, {"choice": "Yes", "answers": {}, "note": ""}, "panel", "t2"
        )
        self.assertEqual(copies(), [])

    def test_only_the_hubs_own_copies_are_deleted(self):
        queue = attention.queue_dir(self.home)
        (queue / attention.FILES / "shop").mkdir(parents=True)
        for name in ("page.md", "files/loose.md", "files/shop/../../page.md", "files/../page.md"):
            (queue / name).write_text("x")
            attention.drop_copy(queue, str(queue / name))
            with self.subTest(name):
                self.assertTrue((queue / name).is_file())
        attention.drop_copy(queue, "")

    def test_a_worker_raises_a_copy_of_its_own_file(self):
        (self.tree / "a.md").write_text("a")
        (self.home / "secret").write_text("s")
        (self.tree / "link").symlink_to(self.home / "secret")
        (self.tree / "in").symlink_to(self.home)
        os.mkfifo(self.tree / "pipe")
        h = self.worker()
        copy = Path(h._own_copy(str(self.tree / "a.md")))
        (self.tree / "a.md").unlink()
        (self.tree / "a.md").symlink_to(self.home / "secret")
        self.assertEqual((copy.read_text(), copy.is_relative_to(self.tree)), ("a", False))
        for name in ("a.md", "link", "in/secret", "../secret"):
            with self.subTest(name), self.assertRaisesRegex(Refused, "only one in your folder"):
                h._own_copy(str(self.tree / name))
        for name in ("pipe", ".", "missing"):
            with self.subTest(name), self.assertRaises(Refused):
                h._own_copy(str(self.tree / name))
        with patch.dict(os.environ):
            del os.environ[worker_repo.FOLDER]
            self.assertEqual(h._own_copy("/any/file.md"), "/any/file.md")

    def manager_push(self, changes, **args):
        """push_worker as the initiative manager calls it, on a push that was held for `changes`."""
        h = self.manager()
        self.went = []
        sha, repo = "a" * 40, own_repos.Repo("acme/shop", "dev")
        with (
            patch.object(worker_repo.Tree, "held", return_value=(sha, changes)),
            self.outgoing("app/a.py"),
            patch.object(
                worker_repo.Tree, "push", side_effect=lambda **k: self.went.append(k) or ("feat/cart", repo, sha)
            ),
        ):
            return worker_repo.specs(h)["push_worker"]["handler"](**args)

    def test_its_manager_pushes_ci_files_by_the_commit_it_saw(self):
        sha = "a" * 40
        with (
            self.assertRaisesRegex(Refused, "no base branch"),
            patch.object(worker_repo, "_repos", return_value=[own_repos.Repo("acme/shop", "")]),
        ):
            self.call("push")
        self.assertIn(
            f"+evil\n\nThis runs in CI or deploys. To push it: approve = {sha}", self.manager_push("+evil", worker="t9")
        )
        with self.assertRaisesRegex(Refused, "look again"):
            self.manager_push("+evil", worker="t9", approve="b" * 40)
        self.assertEqual(self.went, [])
        said = self.manager_push("+evil", worker="t9", approve=sha)
        self.assertIn("pushed aaaaaaaaa to feat/cart in acme/shop. It also changes files that run, build", said)
        self.assertEqual(self.went, [{"approved": sha}])
        for hidden in ("a\0b", "a\rb", "a\x1b[8mb", "a\u202eb", "a\u200bb", "a\u2028b", "+pad\n" * 12_001):
            for args in ({}, {"approve": sha}):
                with self.subTest(hidden[:9], **args), self.assertRaisesRegex(Refused, "can't be approved here"):
                    self.manager_push(hidden, worker="t9", **args)
                self.assertEqual(self.went, [])

    def test_push_worker_takes_no_folder_and_only_a_refused_push(self):
        planted = json.dumps({"agent": "t8", "tool": "push", "folder": "/planted"})
        with self.assertRaises(Refused):
            self.call("github", what="pr", number=1, repo=f"x\n{planted}\u2028{planted}\u2028")
        for worker in (str(self.tree), "t8", "t9", ""):
            with self.subTest(worker), self.assertRaisesRegex(Refused, "no push of a worker"):
                self.manager_push("+evil", worker=worker)

    def test_the_rule_of_another_project_with_the_same_repo_holds_too(self):
        rules = self.home / "bin/projects.toml"
        rules.write_text(rules.read_text() + '[projects.blog]\nrepos = [{ name = "Acme/Shop" }]\ncodex = false\n')
        with self.assertRaisesRegex(Refused, "Codex workers are off for blog"):
            self.call("push")

    def test_the_initiatives_codex_rule_holds_for_a_running_worker(self):
        rules = self.home / "bin/projects.toml"
        rules.write_text(rules.read_text() + "codex = false\n")
        for name, args in (("commit", {"message": "a"}), ("push", {}), ("open_pr", {"title": "a", "body": "b"})):
            with self.subTest(name), self.assertRaisesRegex(Refused, "Codex workers are off for shop"):
                self.call(name, **args)
        with self.assertRaisesRegex(Refused, "Codex workers are off for shop"):
            self.manager_push("+a", worker="t9", approve="a" * 40)
        self.assertEqual(self.went, [])

    def test_a_refusal_is_logged_and_reaches_the_initiative_manager(self):
        with self.assertRaisesRegex(Refused, "has been told"):
            self.call("github", what="pr", number=1, repo="acme/other")
        self.assertEqual([(a[0], a[2]) for a in self.sent], [("shop", "refused")])
        log = next(Path(self.home).glob(f"**/{worker_repo.LOG}"))
        self.assertEqual(json.loads(log.read_text())["tool"], "github")

    def test_a_base_that_is_not_known_is_refused(self):
        no_base = patch.object(worker_repo, "_repos", return_value=[own_repos.Repo("acme/shop", "")])
        with no_base, self.assertRaisesRegex(Refused, "no base branch"):
            self.call("open_pr", title="a", body="b")
