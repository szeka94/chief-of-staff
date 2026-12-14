"""The signals tag audit uses the selected home's log and its manager's initiative names."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1]


class SignalsCliTest(unittest.TestCase):
    def test_tags_reads_only_selected_home(self) -> None:
        with TemporaryDirectory() as tmp:
            manager = Path(tmp)
            home = manager / "initiatives" / "shop"
            state = home / ".signals"
            state.mkdir(parents=True)
            (home / "manager.toml").write_text(
                f'[instance]\nkind = "initiative"\ninitiative = "shop"\nparent = "{manager}"\n', encoding="utf-8"
            )
            (home / "initiative.toml").touch()
            sources = home / "sources"
            sources.mkdir()
            (sources / "orders.py").write_text('raise AssertionError("sources must not load")', encoding="utf-8")
            now = 30 * 86400
            rows = [(0, "shop"), (1, "shop"), (now, "blog"), (-1, "blog"), (now, "")]
            journal = "".join(json.dumps({"ts": ts, "tag": tag}) + "\n" for ts, tag in rows)
            log = state / "log.jsonl"
            log.write_text(journal, encoding="utf-8")
            spec = spec_from_file_location("signals_cli_b1", CORE / "bin" / "signals.py")
            cli = module_from_spec(spec)
            with patch.dict("os.environ", {"MANAGER_HOME": str(home)}):
                spec.loader.exec_module(cli)
            output = io.StringIO()
            with (
                patch.object(sys, "argv", ["signals.py", "--tags"]),
                patch.object(cli.time, "time", return_value=now),
                redirect_stdout(output),
            ):
                self.assertEqual(cli.main(), 0)
            self.assertEqual(output.getvalue(), "blog: 1 (unknown)\nshop: 2\n")
            self.assertEqual(list(state.iterdir()), [log])
            self.assertEqual(log.read_text(encoding="utf-8"), journal)
