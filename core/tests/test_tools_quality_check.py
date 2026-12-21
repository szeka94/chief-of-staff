"""Exercise the contributor checks directly, with disposable input trees."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# tools/ sits at the checkout's root. A home beside its code reaches these tests through its core/
# link, so the root is found from the resolved file, not from where pytest was started.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.quality import check  # noqa: E402


class QualityTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.old = self.root / "old"
        self.old.mkdir()

    def write(self, relative: str, source: str, *, baseline: bool = False) -> None:
        path = (self.old if baseline else self.root) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")

    def test_change_file_list_includes_untracked_and_extensionless_python(self) -> None:
        for path in ("core/lib/shop.py", "tools/blog.py", "core/harness/pi/bin/claude", "core/templates/source.py"):
            self.write(path, "")
        with patch.object(
            check,
            "_run",
            side_effect=[
                b"core/lib/shop.py\0",
                b"tools/blog.py\0core/templates/source.py\0",
                b"core/harness/pi/bin/claude\0core/lib/acme.py\0",
            ],
        ):
            self.assertEqual(
                check._changed_python(self.root, "HEAD"),
                (
                    ["core/lib/shop.py", "tools/blog.py"],
                    ["core/harness/pi/bin/claude"],
                ),
            )

    def test_diff_hunks_count_additions_but_not_removals(self) -> None:
        patch_text = b"@@ -3 +3 @@\n-old\n+new\n@@ -6 +5,0 @@\n-old\n@@ -9,0 +9,2 @@\n+new\n+new\n"
        with patch.object(check, "_run", return_value=patch_text):
            self.assertEqual(check._added_lines(self.root, "HEAD", "core/lib/shop.py"), {3, 9, 10})

    def test_snapshot_copies_baseline_without_following_links(self) -> None:
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as archive:
            member = tarfile.TarInfo("core/lib/shop.py")
            member.size = 5
            archive.addfile(member, io.BytesIO(b"shop\n"))
            link = tarfile.TarInfo("core/lib/blog.py")
            link.type = tarfile.SYMTYPE
            link.linkname = "shop.py"
            archive.addfile(link)
        with patch.object(check, "_run", return_value=data.getvalue()):
            check._snapshot(self.root, "HEAD", self.old)
        self.assertEqual((self.old / "core/lib/shop.py").read_bytes(), b"shop\n")
        self.assertFalse((self.old / "core/lib/blog.py").exists())

    def test_lint_new_files_touched_lines_and_count_ratchet(self) -> None:
        shop, blog = "core/lib/shop.py", "core/lib/blog.py"
        self.write(shop, "", baseline=True)

        def lint(finding_root, *args, **_options):
            if "format" in args:
                return b"Would reformat: core/lib/blog.py\n"
            if blog in args:
                found = [(blog, "F401", 2)]
            elif finding_root == self.old:
                found = [(shop, "D100", 1)]
            else:
                found = [(shop, "D100", 3), (shop, "F401", 5)]
            return json.dumps(
                [
                    {"filename": str(finding_root / p), "code": code, "location": {"row": line}, "message": "finding"}
                    for p, code, line in found
                ]
            ).encode()

        with patch.object(check, "_run", side_effect=lint):
            self.assertEqual(
                check._lint_bar(self.root, self.old, [blog], {shop: {3}}),
                [
                    f"new file {blog}:2 F401 finding",
                    f"Would reformat: {blog}",
                    f"{shop}: F401 went from 0 to 1",
                    f"added line {shop}:3 D100 finding",
                ],
            )

    def test_type_ratchet_ignores_line_shifts_not_new_errors(self) -> None:
        shop, blog = "core/lib/shop.py", "core/lib/blog.py"
        self.write(shop, "", baseline=True)
        self.write(shop, "")
        responses = [
            f"{blog}:5:2: error: strict failure\n",
            f"{shop}:1: error: old finding\n",
            f"{shop}:90: error: old finding\n{shop}:91: error: new finding\n",
        ]
        with patch.object(check, "_run", side_effect=[r.encode() for r in responses]) as run:
            self.assertEqual(
                check._type_bar(self.root, self.old, [blog], {}),
                [
                    f"strict {blog}:5 mypy strict failure",
                    f"new type error {shop}:91 mypy new finding",
                ],
            )
        self.assertIn("--strict", run.call_args_list[0].args)

    def test_strict_judges_only_the_new_files_not_what_they_import(self) -> None:
        shop, blog = "core/lib/shop.py", "core/lib/blog.py"
        self.write(shop, "", baseline=True)
        self.write(shop, "")
        responses = [f"{blog}:5:2: error: strict failure\n{shop}:7:1: error: untyped import\n", "", ""]
        with patch.object(check, "_run", side_effect=[r.encode() for r in responses]):
            self.assertEqual(check._type_bar(self.root, self.old, [blog], {}), [f"strict {blog}:5 mypy strict failure"])

    def test_purity_and_names(self) -> None:
        source = """\
from datetime import datetime as stamp
from os import environ as settings
from pathlib import Path
import time as clock

SAVED = settings
HOME = Path.home()
print(stamp.now())

def format_time(seconds):
    return clock.gmtime(seconds)
"""
        path = "core/lib/email/shop.py"
        self.write(path, source)
        bad = check._shape(path, self.root, self.old, None)
        self.assertEqual(len(bad), 5)
        for reason in (
            "os.environ",
            "pathlib.Path.home",
            "datetime.datetime.now",
            "runs at import",
            "email is a standard",
        ):
            self.assertTrue(any(reason in finding for finding in bad), reason)
        self.write("core/lib/env.py", "from os import environ\nVALUES = environ\n")
        self.assertEqual(check._shape("core/lib/env.py", self.root, self.old, None), [])

    def test_shape_ratchets_functions_and_checks_new_file_length(self) -> None:
        path = "core/lib/shop.py"
        source = "def shop():\n" + "    pass\n" * 50
        self.write(path, source, baseline=True)
        self.write(path, source)
        self.assertEqual(check._shape(path, self.root, self.old, {51}), [])
        self.write(path, source + "    pass\n")
        self.assertIn("52 lines", check._shape(path, self.root, self.old, {52})[0])
        self.write(path, source + "# shop\n" * 350)
        self.assertIn("at most 400 lines", check._shape(path, self.root, self.old, None)[-1])

    def test_suppressions_and_syntax_fail(self) -> None:
        path = "core/tests/test_shop.py"
        self.write(path, 'text = "# noqa"\nvalue = 1  # noqa\n')
        self.assertEqual(check._shape(path, self.root, self.old, None), [f"{path}:2 suppresses a quality check"])
        self.assertEqual(check._shape(path, self.root, self.old, {1}), [])
        self.write(path, "def ?\n")
        self.assertIn("not Python 3.9", check._shape(path, self.root, self.old, None)[0])

    def test_check_runs_all_checks_against_one_snapshot(self) -> None:
        path = "core/lib/shop.py"
        self.write(path, "")
        replies = [b"base\n", b"", path.encode() + b"\0", b"", b"52\t10\tcore/lib/hub.py\n"]
        with (
            patch.object(check, "_run", side_effect=replies),
            patch.object(check, "_snapshot") as snapshot,
            patch.object(check, "_lint_bar", return_value=["lint"]) as lint,
            patch.object(check, "_type_bar", return_value=["types"]) as types,
        ):
            bad = check.check(self.root, "HEAD")
        self.assertEqual(bad[1:], ["lint", "types"])
        self.assertIn("hub.py grew", bad[0])
        self.assertEqual(lint.call_args.args[1], types.call_args.args[1])
        self.assertEqual(snapshot.call_args.args, (self.root, "base", lint.call_args.args[1]))

    def test_main_reports_success_findings_and_tool_failures(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()) as report, patch.object(check, "check", return_value=[]):
            self.assertEqual(check.main(["--base", "HEAD"]), 0)
        self.assertIn("passed", report.getvalue())
        with (
            contextlib.redirect_stdout(io.StringIO()) as report,
            patch.object(check, "check", return_value=["finding"]),
        ):
            self.assertEqual(check.main(["--base", "HEAD"]), 1)
        self.assertIn("finding", report.getvalue())
        failure = subprocess.CompletedProcess(["git"], 1, b"", b"bad base")
        with (
            contextlib.redirect_stderr(io.StringIO()) as report,
            patch.object(check.subprocess, "run", return_value=failure),
        ):
            self.assertEqual(check.main(["--base", "HEAD"]), 1)
        self.assertIn("bad base", report.getvalue())
