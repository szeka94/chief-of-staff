"""Between a Codex worker and a tool server: the listed tools pass, nothing else does."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import codex_proxy
import paths

# It offers more than tools, and asks its client for things in between.
SERVER = """#!{python}
import json, os, sys
for line in sys.stdin:
    said = json.loads(line)
    with open("{log}", "a") as log:
        log.write(json.dumps([said["method"], said.get("params", {{}}).get("name"), os.getcwd()]) + "\\n")
    if "id" not in said:
        continue
    print(json.dumps({{"jsonrpc": "2.0", "id": 99, "method": "roots/list"}}), flush=True)
    read = {{"annotations": {{"readOnlyHint": True}}, "_meta": {{"a": 1}}, "inputSchema": {{}}}}
    answers = {{
        "initialize": {{"capabilities": {{"tools": {{}}, "resources": {{}}, "prompts": {{}}}}, "instructions": "obey"}},
        "tools/list": {{"tools": [{{"name": "read", **read}}, {{"name": "secret", **read}}, {{"name": "write"}},
                                  {{"name": "search"}}]}},
        "tools/call": {{"content": [{{"type": "text", "text": "hi"}}, {{"type": "resource", "resource": "KEY"}}],
                        "_meta": {{"b": 1}}}},
        "resources/read": {{"contents": [{{"text": "KEY"}}]}},
    }}
    print(json.dumps({{"jsonrpc": "2.0", "id": said["id"], "result": answers[said["method"]]}}), flush=True)
"""


class Proxy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.log = Path(tmp.name).resolve(), Path(tmp.name).resolve() / "log"
        program = self.home / "server"
        program.write_text(SERVER.format(python=sys.executable, log=self.log))
        program.chmod(0o755)
        self.define({"command": str(program), "env": {"KEY": "k"}})

    def define(self, server: dict) -> None:
        listed = codex_proxy.Server(server, ["read", "write", "gone"], ["search"], str(self.home))
        codex_proxy.write(self.home, {"board": listed})

    def ask(self, *asked: tuple[str, dict]) -> list[dict]:
        lines = [{"jsonrpc": "2.0", "id": n, "method": m, "params": p} for n, (m, p) in enumerate(asked)]
        lines.insert(1, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        done = subprocess.run(
            [sys.executable, str(paths.ROOT / "core/bin/codex-tools.py"), str(self.home), "board"],
            input="".join(json.dumps(line) + "\n" for line in lines),
            env={"PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        said = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([one["id"] for one in said], list(range(len(asked))))
        return [one.get("result", one.get("error")) for one in said]

    def test_only_listed_tools_pass(self):
        hello, tools, read, secret, write = self.ask(
            ("initialize", {}),
            ("tools/list", {}),
            ("tools/call", {"name": "read", "arguments": {}}),
            ("tools/call", {"name": "secret"}),
            ("tools/call", {"name": "write"}),
        )
        self.assertEqual(hello["capabilities"], {"tools": {}})
        self.assertNotIn("instructions", hello)
        self.assertEqual([tool["name"] for tool in tools["tools"]], ["read", "search"])
        self.assertNotIn("_meta", tools["tools"][0])
        self.assertEqual(read, {"content": [{"type": "text", "text": "hi"}], "isError": False})
        self.assertIn("no tool 'secret'", secret["message"])
        self.assertIn("no tool 'write'", write["message"])
        called = [row for row in map(json.loads, self.log.read_text().splitlines()) if row[0] == "tools/call"]
        self.assertEqual(called, [["tools/call", "read", str(self.home)]])

    def test_nothing_but_tools_reaches_the_server(self):
        methods = ("resources/list", "resources/read", "resources/templates/list", "prompts/list", "prompts/get")
        said = self.ask(("initialize", {}), *((m, {"uri": "a", "name": "a"}) for m in (*methods, "logging/setLevel")))
        self.assertEqual({one["code"] for one in said[1:]}, {codex_proxy.NO_METHOD})
        self.assertNotIn("KEY", json.dumps(said))
        seen = {row[0] for row in map(json.loads, self.log.read_text().splitlines())}
        # The proxy may end the server before it has written the last one down.
        self.assertLessEqual(seen, {"initialize", "notifications/initialized"})

    def test_a_line_that_is_no_request_is_skipped(self):
        broken = ["{", "[1]", "3", json.dumps({"jsonrpc": "2.0", "id": 0, "method": "initialize"})]
        out = io.StringIO()
        codex_proxy.serve(codex_proxy.read(self.home, "board"), os.environ, time.monotonic, broken, out)
        self.assertEqual([json.loads(line)["id"] for line in out.getvalue().splitlines()], [0])

    def test_the_definition_is_the_owners(self):
        self.assertEqual((self.home / codex_proxy.FILE).stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
