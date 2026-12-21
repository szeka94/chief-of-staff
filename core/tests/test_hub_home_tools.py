"""A home's own hub tools: listed after the core ones, never replacing one, and their resources."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path
from textwrap import dedent

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hubtools import catalog
from test_cos_mcp import Base, cos_mcp

DESK = dedent("""
    from hubtools.base import Refused, S, _schema, _specs
    from hub import MANAGER

    URI = "ui://shop/desk.html"

    def resource(session, method, params):
        if method == "resources/list":
            return {"resources": [{"name": "Desk", "uri": URI}]}
        if method == "resources/read" and params.get("uri") == URI:
            return {"contents": [{"uri": URI, "text": "<p>desk</p>"}]}
        return None

    def specs(session):
        if session.role != MANAGER:
            return {}
        def read_desk(initiative):
            if initiative != "shop":
                raise Refused("no desk for " + initiative)
            return "shop desk"
        entries = _specs([("read_desk", "Read a desk.", _schema({"initiative": S}, ["initiative"]), read_desk),
                          ("send", "A home cannot replace a core tool.", _schema({}, []), lambda: "")])
        entries["read_desk"]["_meta"] = {"ui": {"resourceUri": URI}}
        return entries
""")


class HomeTools(Base):
    def write(self, name: str, text: str) -> Path:
        folder = self.home / catalog.HOME_TOOLS
        folder.mkdir(exist_ok=True)
        path = folder / name
        path.write_text(text)
        return path

    def test_home_tools_follow_the_core_ones_and_answer_calls(self) -> None:
        self.write("desk.py", DESK)
        self.write("_helper.py", "raise SystemExit")
        self.write("broken.py", "def specs(:\n")
        manager = self.hub(self.home, "t1")
        names = [tool["name"] for tool in manager.tools()]
        self.assertEqual(names[-1], "read_desk")
        self.assertEqual(names.count("send"), 1)
        self.assertEqual(manager.call("read_desk", {"initiative": "shop"}), "shop desk")
        with self.assertRaisesRegex(cos_mcp.Refused, "no desk for blog"):
            manager.call("read_desk", {"initiative": "blog"})
        worker = self.hub(self.home, "t3", agent=True)
        self.assertNotIn("read_desk", [tool["name"] for tool in worker.tools()])

    def test_a_changed_file_is_loaded_again(self) -> None:
        path = self.write("blog.py", "def specs(session):\n    return {}\n")
        manager = self.hub(self.home, "t1")
        self.assertNotIn("blog_tool", [t["name"] for t in manager.tools()])
        path.write_text(
            dedent("""
            from hubtools.base import _schema, _specs
            def specs(session):
                return _specs([("blog_tool", "Blog.", _schema({}, []), lambda: "ok")])
        """)
        )
        stamp = path.stat().st_mtime_ns + 1_000_000
        os.utime(path, ns=(stamp, stamp))
        self.assertEqual(manager.call("blog_tool", {}), "ok")

    def test_server_announces_and_serves_home_resources(self) -> None:
        manager = self.hub(self.home, "t1")
        plain = cos_mcp.Server(manager, out=io.StringIO())
        reply = plain.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertNotIn("resources", reply["result"]["capabilities"])
        self.assertEqual(
            plain.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "ui://x"}})["error"][
                "code"
            ],
            -32002,
        )
        self.write("desk.py", DESK)
        server = cos_mcp.Server(manager, out=io.StringIO())
        reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(reply["result"]["capabilities"]["resources"], {})
        listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})["result"]
        self.assertEqual(listed, {"resources": [{"name": "Desk", "uri": "ui://shop/desk.html"}]})
        templates = server.handle({"jsonrpc": "2.0", "id": 3, "method": "resources/templates/list"})["result"]
        self.assertEqual(templates, {"resourceTemplates": []})
        read = server.handle(
            {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": "ui://shop/desk.html"}}
        )["result"]
        self.assertEqual(read["contents"][0]["text"], "<p>desk</p>")
        missing = server.handle({"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "ui://x"}})
        self.assertEqual(missing["error"]["code"], -32002)
        tools = server.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/list"})["result"]["tools"]
        desk = next(tool for tool in tools if tool["name"] == "read_desk")
        self.assertEqual(desk["_meta"], {"ui": {"resourceUri": "ui://shop/desk.html"}})
        json.dumps(tools)


if __name__ == "__main__":
    import unittest

    unittest.main()
