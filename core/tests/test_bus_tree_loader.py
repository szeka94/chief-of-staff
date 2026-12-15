"""An install tree is executable configuration, with a safe manager fallback."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from bus.event import Event
from bus.tree import Drop, Pick, Raise, Route, classify
from bus.tree_loader import DEFAULT_ROOT, check, load

CORE = Path(__file__).resolve().parents[1]


class LoaderTests(unittest.TestCase):
    def test_bad_files_report_why_and_route_to_manager(self) -> None:
        for source, failure in (
            (None, "FileNotFoundError"),
            ("ROOT = (", "SyntaxError"),
            ("pass", "ROOT"),
            ("raise RuntimeError('broken tree')", "broken tree"),
            ("raise SystemExit(1)", "SystemExit"),
            ("from bus.tree import Raise\nROOT = Raise('shop')", "invalid Raise.kind"),
        ):
            with self.subTest(failure=failure), TemporaryDirectory() as temp:
                path = Path(temp) / "tree.py"
                if source is not None:
                    path.write_text(source, encoding="utf-8")
                root, problem = load(path)
                self.assertIs(root, DEFAULT_ROOT)
                self.assertIn(failure, problem)
                self.assertFalse((path.parent / "__pycache__").exists())

    def test_load_and_evaluate_install_tree(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "tree.py"
            source = (
                "from bus.tree import Drop, Rule\n"
                "ROOT = Rule('routine', lambda r: r.kind == 'statement', Drop('routine'))\n"
            )
            path.write_text(source, encoding="utf-8")
            root, problem = load(path)
            self.assertEqual(problem, "")
            event = Event("orders:1", "orders", "statement", "Private text", 1)
            self.assertEqual(classify(event, root).leaf, Drop("routine"))
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_template_is_clean(self) -> None:
        root, problem = load(CORE / "templates" / "tree.py")
        self.assertEqual(problem, "")
        self.assertEqual(root, Route(("manager",)))
        self.assertEqual(check(root, known_listeners={"manager"}), [])

    def test_check_detects_cycle_not_shared_subtree(self) -> None:
        leaf = Route(("manager",))
        branches = {"shop": leaf, "blog": leaf}
        root = Pick("initiative", lambda _: "shop", branches)
        self.assertEqual(check(root), [])
        branches["acme"] = root
        self.assertEqual(check(root), ["cycle in tree at acme"])

    def test_check_reports_invalid_leaf_and_unknown_listeners(self) -> None:
        root = Pick(
            "initiative",
            lambda _: "shop",
            {"shop": Raise("shop"), "blog": Route(("manager", "im.blog"), fyi=("im.acme",), level="later")},
        )
        self.assertEqual(
            check(root, known_listeners={"manager"}),
            [
                "shop: invalid Raise.kind 'shop'",
                "blog: unknown listener 'im.blog'",
                "blog: unknown listener 'im.acme'",
                "blog: invalid Route level 'later'",
            ],
        )


class SignalsClassifyTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.manager = Path(temp.name)
        self.home = self.manager / "initiatives" / "shop"
        self.state = self.home / ".signals"
        self.state.mkdir(parents=True)
        (self.home / "manager.toml").write_text(
            f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{self.manager}"\n', encoding="utf-8"
        )
        (self.home / "sources").mkdir()
        (self.home / "sources" / "orders.py").write_text(
            'raise AssertionError("sources must not load")', encoding="utf-8"
        )
        self.log = self.state / "log.jsonl"
        self.journal = (
            "".join(
                json.dumps({"ts": idx, "id": f"orders:{idx}", "tag": "shop", "text": "Private text"}) + "\n"
                for idx in range(1, 23)
            )
            + "{"
        )
        self.log.write_text(self.journal, encoding="utf-8")
        self.tree = self.manager / "signals" / "tree.py"
        self.tree.parent.mkdir()
        spec = spec_from_file_location("signals_cli_b3", CORE / "bin" / "signals.py")
        self.cli = module_from_spec(spec)
        with patch.dict("os.environ", {"MANAGER_HOME": str(self.home)}):
            spec.loader.exec_module(self.cli)

    def invoke(self, *args: str) -> tuple[str, str]:
        """Run the CLI in-process with the selected temporary home."""
        output, error = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["signals.py", *args]), redirect_stdout(output), redirect_stderr(error):
            self.assertEqual(self.cli.main(), 0)
        return output.getvalue(), error.getvalue()

    def test_classify_uses_manager_tree_and_selected_journal_without_writes(self) -> None:
        self.tree.write_text(
            "from bus.tree import Pick, Keep\n"
            "ROOT = Pick('initiative', lambda r: r.facts.get('initiative'), {'shop': Keep()})\n",
            encoding="utf-8",
        )
        before = sorted(self.manager.rglob("*"))
        output, error = self.invoke("--classify", "2")
        self.assertEqual(output.splitlines(), ["orders:21: shop → Keep()", "orders:22: shop → Keep()"])
        self.assertEqual(error, "")
        self.assertEqual(sorted(self.manager.rglob("*")), before)
        self.assertEqual(self.log.read_text(encoding="utf-8"), self.journal)

    def test_classify_default_count_and_missing_tree(self) -> None:
        output, error = self.invoke("--classify")
        lines = output.splitlines()
        self.assertEqual(len(lines), 20)
        self.assertTrue(lines[0].startswith("orders:3: ROOT → Route(owner_chain=('manager',)"))
        self.assertTrue(lines[-1].startswith("orders:22: ROOT → Route(owner_chain=('manager',)"))
        self.assertEqual(len(error.splitlines()), 1)
        self.assertIn("using the manager route", error)
        self.assertEqual(self.invoke("--classify", "0")[0], "")


class ExtendedLoaderTests(unittest.TestCase):
    def test_load_lookup_with_model_branch_and_validate_both(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "tree.py"
            code = (
                "from bus.tree import Keep, Lookup, Model, ModelAnswer\n"
                "model = Model('review', lambda _: ModelAnswer('yes', 0.8), 0.7, {'yes': Keep()})\n"
                "ROOT = Lookup('books', 'in_books', {'shop': model})\n"
            )
            path.write_text(code, encoding="utf-8")
            root, problem = load(path)
            self.assertEqual(problem, "")
            self.assertEqual(check(root), [])
            path.write_text(code + "ROOT = model\n", encoding="utf-8")
            self.assertEqual(load(path)[1], "")
            path.write_text(code.replace("0.7", "1.1"), encoding="utf-8")
            self.assertIn("ROOT: Model needs", load(path)[1])
            path.write_text(code.replace("in_books", "../in_books"), encoding="utf-8")
            self.assertIn("ROOT: Lookup needs a program stem", load(path)[1])
