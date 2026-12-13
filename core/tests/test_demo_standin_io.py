"""Exercise the executable's process and terminal adapters with local streams."""

from __future__ import annotations

import json
import os
import sys
import unittest
from io import StringIO
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "lib"))

from demo.manifest import write_json
from demo.model import derive_key
from demo.standin_io import TerminalIO, _HubLines, _TypedLines, launch_process


class ProcessTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.demo = base / "demo"
        home = self.demo / "home"
        home.mkdir(parents=True)
        (home / "initiatives/shop").mkdir(parents=True)
        shop = home / "initiatives/shop"
        (shop / "manager.toml").write_text(f'[instance]\nkind="initiative"\ninitiative="shop"\nparent="{home}"\n')
        self.work = self.demo / "work/shop"
        self.work.mkdir(parents=True)
        (self.demo / "os-home").mkdir()
        key = derive_key(self.demo)
        write_json(self.demo / ".cos-demo", {"version": 1, "key": key, "dir": str(self.demo)})
        herdr = self.demo / ".herdr"
        (home / "manager.toml").write_text(f'[machine]\nkey="{key}"\nherdr_home="{herdr}"\n')
        self.env = {
            "COS_DEMO_DIR": str(self.demo),
            "HC_TERMINAL_ID": "t2",
            "HC_SESSION": f"cos-{key}",
            "HERDR_APP_HOME": str(herdr),
            "COS_HUB_DIR": str(base / f"cos-hub-{key}"),
            "XDG_RUNTIME_DIR": str(base),
            "HC_SCOPE": "other",
            "CLAUDE_CODE_SESSION_ID": "other",
        }
        self.config = "--mcp-config=" + json.dumps(
            {
                "mcpServers": {
                    "cos": {
                        "command": "python3",
                        "args": [
                            str(CORE / "bin/cos-mcp.py"),
                            "--home",
                            str(shop),
                            "--channel",
                        ],
                    }
                }
            }
        )
        self.window = json.dumps(
            {
                "spaces": [
                    {
                        "name": "shop",
                        "tabs": [
                            {
                                "name": "manager",
                                "terminals": [
                                    {"terminal": "t2", "cwd": str(self.work)},
                                ],
                            }
                        ],
                    }
                ]
            }
        )
        self.screen = StringIO()
        input_path = base / "input"
        input_path.write_text("\n")
        self.input = input_path.open()
        self.addCleanup(self.input.close)
        self.terminal = TerminalIO(self.work, self.input, self.screen, lambda: 2, lambda _: None)

    def test_lookup_and_stdio(self):
        child = MagicMock()
        child.stdin = MagicMock(wraps=StringIO())
        child.stdout = StringIO('{"id":1,"result":{}}\n{"id":2,"result":{"tools":[]}}\n')
        child.wait.side_effect = TimeoutExpired("cos-mcp.py", 5)
        with (
            patch("demo.standin_io.subprocess.run", return_value=CompletedProcess([], 0, self.window)) as command,
            patch("demo.standin_io.subprocess.Popen") as start,
        ):
            start.return_value.__enter__.return_value = child
            self.assertEqual(launch_process([self.config, "-p", "Ready"], self.env, CORE.parent, self.terminal), 0)
        self.assertEqual(command.call_args.args[0], ["herdr-app", "ls"])
        self.assertNotIn("HC_SCOPE", command.call_args.kwargs["env"])
        child_env = start.call_args.kwargs["env"]
        self.assertEqual(child_env["HC_TERMINAL_ID"], "t2")
        self.assertEqual(child_env["HOME"], str(self.demo / "os-home"))
        self.assertNotEqual(child_env["CLAUDE_CODE_SESSION_ID"], "other")
        self.assertIn("Ready for shop.", self.screen.getvalue())
        methods = [json.loads(call.args[0])["method"] for call in child.stdin.write.call_args_list]
        self.assertEqual(methods, ["initialize", "notifications/initialized", "tools/list"])
        child.kill.assert_called_once()

    def test_missing_terminal_and_bad_config_do_not_start_hub(self):
        for window, argv, message in [
            (self.window, ["--unknown"], "unknown argument"),
            ('{"spaces": []}', [], "not in the demo window"),
        ]:
            with (
                self.subTest(argv=argv),
                patch("demo.standin_io.subprocess.run", return_value=CompletedProcess([], 0, window)),
                patch("demo.standin_io.subprocess.Popen") as start,
                self.assertRaisesRegex(ValueError, message),
            ):
                launch_process(argv, self.env, CORE.parent, self.terminal)
            start.assert_not_called()

    def test_stream_polls_do_not_lose_buffered_lines(self):
        read, write = os.pipe()
        self.addCleanup(os.close, write)
        with os.fdopen(read) as stream:
            typed = _TypedLines(stream)
            self.assertEqual(typed.poll(), "")
            os.write(write, b"shop\nblog\r\nac")
            self.assertEqual(typed.poll(), "shop")
            self.assertEqual(typed.poll(), "blog")
            self.assertEqual(typed.poll(), "")
            os.write(write, b"me\n")
            self.assertEqual(typed.poll(), "acme")
        hub = _HubLines(StringIO("first\nnext\n"))
        self.assertEqual(hub.readline(), "first\n")
        self.assertEqual(hub.readline(), "next\n")
        hub.lines.put("")
        self.assertEqual(hub.poll(), "")
        self.assertTrue(hub.closed)
