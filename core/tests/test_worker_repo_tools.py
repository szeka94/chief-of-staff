"""The hub tools an unattended worker uses for its repo, with GitHub played by a stand-in `gh`."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import hub
import own_repos
import test_cos_mcp
from hubtools import worker_repo
from hubtools.base import Refused


class WorkerRepo(test_cos_mcp.Base):
    def setUp(self):
        super().setUp()
        self.tree, self.said = self.home / "tree", self.home / "gh.log"
        gh = self.home / "bin/gh"
        gh.parent.mkdir(exist_ok=True)
        gh.write_text(
            f'#!/bin/sh\nprintf "%s\\n" "$*" >> {self.said}\ncase "$1" in api) cat >> {self.said}; '
            "echo '{\"html_url\":\"https://github.com/acme/shop/pull/7\"}';; *) echo '[]';; esac\n"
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

    def call(self, name, **args):
        return worker_repo.specs(self.worker())[name]["handler"](**args)

    def test_only_a_worker_with_a_folder_has_them(self):
        self.assertEqual(sorted(worker_repo.specs(self.worker())), ["commit", "github", "open_pr", "push"])
        h = self.worker()
        h.role = hub.INITIATIVE_MANAGER
        self.assertEqual(worker_repo.specs(h), {})
        with patch.dict(os.environ):
            del os.environ[worker_repo.FOLDER]
            self.assertEqual(worker_repo.specs(self.worker()), {})

    def test_the_pull_request_text_is_data_and_names_nobody(self):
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
