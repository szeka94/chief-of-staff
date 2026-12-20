"""The pi bridge and session lookup, with no model calls."""

from __future__ import annotations

import io
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from test_cos import ROOT, Base
from test_cos_mcp import cos_mcp, hub

FIRST = "a0000000-0000-4000-8000-000000000001"
NEXT = "a0000000-0000-4000-8000-000000000002"


class Sessions(Base):
    def setUp(self):
        super().setUp()
        root = Path(self.tmp.name)
        self.spool = root / "hub"
        self.manager_toml()
        self.herdr.add_space("shop", "manager", "term")
        self.term = "t1"
        self.file = self.spool / "sessions" / self.term
        self.file.parent.mkdir(parents=True)
        self.file.write_text(FIRST + "\n", encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_RUNTIME_DIR": str(root / "run")})
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop("CLAUDE_CODE_SESSION_ID", None)

    def mcp(self):
        return cos_mcp.Hub.session(self.home, False, me=self.term, herdr=self.herdr,
                                   spool=hub.Spool(self.spool))

    def test_hub_registers_the_file_and_refreshes_the_label(self):
        h = self.mcp()
        h.register()
        self.assertEqual(self.herdr.labels_of(self.term)["cos.session"], FIRST)
        self.file.write_text(NEXT + "\n", encoding="utf-8")
        server = cos_mcp.Server(h, out=io.StringIO())
        server.watch(mock.Mock(**{"wait.side_effect": [False, True]}))
        self.assertEqual(self.herdr.labels_of(self.term)["cos.session"], NEXT)

    def test_the_variable_wins_without_reading_the_file_even_when_empty(self):
        real = hub.read_session

        def claude_only(root, terminal, folder=hub.PI_SESSIONS):
            if folder != hub.CLAUDE_SESSIONS:
                raise AssertionError("read the pi bridge's file")
            return real(root, terminal, folder)

        with mock.patch.object(hub, "read_session", side_effect=claude_only):
            for id in ("s-shop", ""):
                with self.subTest(id=id), mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": id}):
                    h = self.mcp()
                    h.register()
                    h.refresh_session()
                    self.assertEqual(self.herdr.labels_of(self.term).get("cos.session", ""), id)

    def test_pi_hub_requires_ready_for_the_registered_native_session(self):
        with mock.patch.dict(os.environ, {"COS_HARNESS": "pi"}):
            h = cos_mcp.Hub.session(self.home, False, me=self.term, herdr=self.herdr,
                                   spool=hub.Spool(self.spool), channel=True)
            server = cos_mcp.Server(h, out=io.StringIO())
        h.register()
        server.handle({"method": "notifications/initialized"})
        server.handle({"method": "tools/list", "id": 1})
        self.assertFalse(server.ready.is_set())
        ready = {"method": "claude/channel/ready", "id": 2, "params": {"session": NEXT}}
        self.assertIn("error", server.handle(ready))
        self.assertNotIn(hub.PI_READY_LABEL, self.herdr.labels_of(self.term))
        ready["params"]["session"] = FIRST
        self.assertEqual(server.handle(ready)["result"], {})
        self.assertTrue(server.ready.is_set())
        self.assertEqual(self.herdr.labels_of(self.term)[hub.PI_READY_LABEL], f"{h.pid}:{FIRST}")

    def test_ready_during_idle_fallback_preserves_order_and_delivers_once(self):
        with mock.patch.dict(os.environ, {"COS_HARNESS": "pi"}):
            receiver = cos_mcp.Hub.session(self.home, False, me=self.term, herdr=self.herdr,
                                          spool=hub.Spool(self.spool), channel=True)
        receiver.register()
        output = io.StringIO()
        server = cos_mcp.Server(receiver, out=output)
        snapshot = self.herdr.snapshot

        def live_pi():
            snap = snapshot()
            snap.live[self.term]["agent"] = "pi"
            return snap

        self.herdr.snapshot = live_pi
        fallback = hub.Dispatcher(self.herdr, self.home, receiver.spool)
        for body in ("first prompt", "second prompt"):
            receiver.spool.put(self.term, hub.message(hub.Agent("hub", "hub"), self.term, body))
        self.herdr.statuses[self.term] = "working"
        self.assertEqual(fallback.run_once(), 0)
        self.herdr.statuses[self.term] = "done"
        send = self.herdr.send

        def become_ready(to, text, **kwargs):
            self.assertTrue(kwargs["idle_only"])
            reply = server.handle({"method": "claude/channel/ready", "id": 2, "params": {"session": FIRST}})
            self.assertEqual(reply["result"], {})
            self.assertEqual(receiver.dispatch.run_once(), 0)
            send(to, text, **kwargs)

        with mock.patch.object(self.herdr, "send", side_effect=become_ready):
            self.assertEqual(fallback.run_once(), 1)
        self.assertEqual(receiver.dispatch.run_once(), 1)
        self.assertEqual(fallback.run_once(), 0)
        self.assertIn("first prompt", self.herdr.sent[0][1])
        self.assertNotIn("first prompt", output.getvalue())
        self.assertIn("second prompt", output.getvalue())

    def test_native_session_change_invalidates_ready_marker(self):
        with mock.patch.dict(os.environ, {"COS_HARNESS": "pi"}):
            receiver = cos_mcp.Hub.session(self.home, False, me=self.term, herdr=self.herdr,
                                          spool=hub.Spool(self.spool), channel=True)
        receiver.register()
        server = cos_mcp.Server(receiver, out=io.StringIO())
        ready = {"method": "claude/channel/ready", "id": 2, "params": {"session": FIRST}}
        self.assertIn("result", server.handle(ready))
        self.file.write_text(NEXT + "\n", encoding="utf-8")
        with self.assertRaises(hub.HerdrError):
            server.channel("Old session", {})
        receiver.refresh_session()
        self.assertIn("error", server.handle(ready))
        ready["params"]["session"] = NEXT
        self.assertIn("result", server.handle(ready))
        server.channel("New session", {})
        self.assertNotIn("Old session", server.out.getvalue())

    def test_a_malformed_file_does_not_stop_the_hub(self):
        self.file.write_bytes(b"\xff")
        h = self.mcp()
        h.register()
        self.assertNotIn("cos.session", self.herdr.labels_of(self.term))
        server = cos_mcp.Server(h, out=io.StringIO())
        for data in (b"", b"not a uuid\n", b"\xff", (FIRST + "\n" + NEXT).encode()):
            with self.subTest(data=data):
                self.file.write_bytes(data)
                with mock.patch.object(h.dispatch, "run_once") as deliver:
                    server.watch(mock.Mock(**{"wait.side_effect": [False, True]}))
                deliver.assert_called_once_with()
                self.assertNotIn("cos.session", self.herdr.labels_of(self.term))
        self.file.write_text(NEXT, encoding="utf-8")
        server.watch(mock.Mock(**{"wait.side_effect": [False, True]}))
        self.assertEqual(self.herdr.labels_of(self.term)["cos.session"], NEXT)


class RealPi(unittest.TestCase):
    def test_rpc_check_uses_only_the_adapter_supplied_by_the_box(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = Path(tmp) / "pi-mcp-adapter"
            adapter.mkdir()
            with mock.patch.object(shutil, "which", return_value="pi") as which, \
                    mock.patch.object(Path, "home", side_effect=AssertionError("probed the home")), \
                    mock.patch.object(self, "check_rpc") as check_rpc:
                with mock.patch.dict(os.environ, {"COS_TEST_PI_ADAPTER": str(adapter)}, clear=True):
                    self.test_keep_alive_push_and_session_id_without_a_prompt()
                self.assertEqual(check_rpc.call_args.args[:2], ("pi", adapter))
                which.assert_called_once_with("pi")
                check_rpc.reset_mock()
                with mock.patch.dict(os.environ, {"COS_TEST_PI_ADAPTER": ""}, clear=True):
                    with self.assertRaises(unittest.SkipTest):
                        self.test_keep_alive_push_and_session_id_without_a_prompt()
                check_rpc.assert_not_called()

    def test_keep_alive_push_and_session_id_without_a_prompt(self):
        pi = shutil.which("pi")
        if not pi:
            self.skipTest("pi is not on PATH")
        adapter = os.environ.get("COS_TEST_PI_ADAPTER")
        if not adapter or not Path(adapter).is_dir():
            self.skipTest("pi-mcp-adapter was not supplied by the test box")
        with tempfile.TemporaryDirectory() as tmp:
            self.check_rpc(pi, Path(adapter), Path(tmp))

    def check_rpc(self, pi: str, adapter: Path, root: Path):
        home, agent_dir, runtime, folder = (root / name for name in ("home", "agent", "run", "shop"))
        for path in (home, agent_dir, runtime, folder):
            path.mkdir()
        spool = runtime / "cos-hub"
        stand_in = root / "stand_in.py"
        stand_in.write_text(textwrap.dedent('''\
            import json, sys, threading, time
            from pathlib import Path

            def write(**msg):
                print(json.dumps({"jsonrpc": "2.0", **msg}), flush=True)

            def push_later():
                end = time.monotonic() + 15
                while not Path("push").exists() and time.monotonic() < end:
                    time.sleep(0.01)
                if Path("push").exists():
                    write(method="notifications/claude/channel", params={"content": "Shop is ready.",
                          "meta": {"sender": "t2", "kind": "task", "file": "shop.md"}})

            startup = None
            for line in sys.stdin:
                msg = json.loads(line)
                method = msg.get("method")
                if method == "initialize":
                    write(id=msg["id"], result={"protocolVersion": msg["params"]["protocolVersion"],
                          "capabilities": {"tools": {}, "experimental": {"claude/channel": {}}},
                          "serverInfo": {"name": "cos", "version": "1"}})
                elif method == "notifications/initialized":
                    # A signal is due at startup. Like the hub, hold it until the bridge is listening.
                    startup = {"content": "A line is due.", "meta": {"sender": "signals", "kind": "signals"}}
                elif method == "claude/channel/ready":
                    import os
                    root = Path(os.environ["XDG_RUNTIME_DIR"]) / "cos-hub"
                    native = root / "sessions" / os.environ["HC_TERMINAL_ID"]
                    if msg["params"]["session"] != native.read_text().strip():
                        raise ValueError("READY did not confirm the native Pi session")
                    if startup:
                        write(method="notifications/claude/channel", params=startup)
                        startup = None
                    write(id=msg["id"], result={})
                elif method == "tools/list":
                    write(id=msg["id"], result={"tools": [{"name": "sample", "inputSchema": {"type": "object"}}]})
                    if not Path("started").exists():
                        Path("started").touch()
                        threading.Thread(target=push_later, daemon=True).start()
                elif "id" in msg:
                    write(id=msg["id"], result={})
            '''), encoding="utf-8")
        config = root / "mcp.json"
        config.write_text(json.dumps({"mcpServers": {"cos": {
            "command": sys.executable, "args": [str(stand_in)], "lifecycle": "keep-alive", "directTools": True,
        }}}), encoding="utf-8")
        env = {"HOME": str(home), "PATH": os.environ["PATH"], "MANAGER_HOME": str(home),
               "XDG_RUNTIME_DIR": str(runtime), "HC_TERMINAL_ID": "t1"}
        args = [pi, "--mode", "rpc", "--offline", "--no-session", "--agent-dir", str(agent_dir),
                "--no-extensions", "-e", str(adapter), "-e", str(ROOT / "core" / "pi" / "cos-bridge.ts"),
                "--mcp-config", str(config)]
        log = root / "stderr"
        with log.open("w", encoding="utf-8") as err, subprocess.Popen(
            args, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, text=True,
        ) as proc:
            lines = queue.Queue()

            def read_lines():
                for line in proc.stdout:
                    lines.put(line)

            reader = threading.Thread(target=read_lines, daemon=True)
            reader.start()

            def rpc(command):
                proc.stdin.write(json.dumps({"type": command}) + "\n")
                proc.stdin.flush()
                end = time.monotonic() + 10
                while time.monotonic() < end:
                    try:
                        reply = json.loads(lines.get(timeout=max(0, end - time.monotonic())))
                    except queue.Empty:
                        break
                    except ValueError:
                        continue
                    if reply.get("type") == "response" and reply.get("command") == command:
                        self.assertTrue(reply.get("success"), reply)
                        return reply.get("data", {})
                self.fail(f"No RPC response for {command}: {log.read_text()}")

            try:
                state = rpc("get_state")
                self.assertTrue((folder / "started").is_file(), log.read_text())
                session = hub.read_session(spool, "t1")
                self.assertEqual(str(uuid.UUID(session)), state["sessionId"])
                (folder / "push").touch()
                end = time.monotonic() + 3
                expected = '<channel source="cos" sender="t2" kind="task" file="shop.md">\nShop is ready.\n</channel>'
                while time.monotonic() < end:
                    messages = rpc("get_messages")["messages"]
                    if any(m.get("customType") == "cos-channel" and m.get("content") == expected for m in messages):
                        break
                    time.sleep(0.01)
                else:
                    self.fail(f"No channel message: {messages!r}; {log.read_text()}")
                startup = '<channel source="cos" sender="signals" kind="signals">\nA line is due.\n</channel>'
                self.assertIn(startup, [m.get("content") for m in messages if m.get("customType") == "cos-channel"])
                rpc("new_session")
                new = hub.read_session(spool, "t1")
                self.assertEqual(str(uuid.UUID(new)), rpc("get_state")["sessionId"])
                self.assertNotEqual(new, session)
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                reader.join(timeout=5)
