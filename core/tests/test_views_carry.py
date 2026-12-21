"""Carrying a space's side panes between its Chat and Terminal tabs (core/lib/views/carry.py)."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from views.carry import carry, side


def block(pane: str, weight: float | None = None, **content: object) -> dict:
    node: dict = {"type": "block", "id": pane, "content": content}
    if weight is not None:
        node["size"] = {"weight": weight}
    return node


def row(node_id: str, *children: dict, kind: str = "row") -> dict:
    return {"type": kind, "id": node_id, "children": list(children)}


def ids(node: dict) -> list[str]:
    if node.get("type") == "block":
        return [node["id"]]
    return [i for c in node.get("children", []) for i in ids(c)]


def shape(node: dict) -> object:
    """The tree by its blocks' ids and its containers' kinds, with weights."""
    weight = (node.get("size") or {}).get("weight")
    if node.get("type") == "block":
        return (node["id"], weight)
    return (node["type"], weight, [shape(c) for c in node["children"]])


def world(agent_root: dict, chat_root: dict) -> list[dict]:
    return [{"id": "sp", "tabs": [{"id": "tb-a", "root": agent_root}, {"id": "tb-c", "root": chat_root}]}]


class Carry(unittest.TestCase):
    def test_a_side_pane_is_a_mod_pane_but_a_chat(self) -> None:
        self.assertTrue(side(block("d", mod="project-desk")))
        self.assertTrue(side(row("c", block("d", mod="project-desk"), block("t", mod="todo"), kind="column")))
        self.assertFalse(side(block("c", mod="chat", props={"thread": "manager"})))
        self.assertFalse(side(block("t", terminal="t1")))
        self.assertFalse(side(row("r", block("d", mod="doc"), block("t", terminal="t1"))))

    def test_the_desk_and_its_todo_go_to_the_terminal_and_come_back_as_they_were(self) -> None:
        desk = row("col", block("p-desk", mod="project-desk"), block("p-todo", mod="todo"), kind="column")
        desk["size"] = {"weight": 0.5}
        chat_root = row("tb-c", block("p-chat", 0.25, mod="chat"), block("p-doc", 0.25, mod="doc"), desk)
        spaces = world(row("tb-a", block("p-t1", terminal="t1")), chat_root)
        before = copy.deepcopy(spaces)
        self.assertTrue(carry(spaces, "tb-c", "tb-a"))
        agent, chat = spaces[0]["tabs"][0]["root"], spaces[0]["tabs"][1]["root"]
        self.assertEqual(
            shape(agent),
            ("row", None, [("p-t1", 0.25), ("p-doc", 0.25), ("column", 0.5, [("p-desk", None), ("p-todo", None)])]),
        )
        self.assertEqual(agent["id"], "tb-a")
        self.assertEqual(ids(chat), ["p-chat"])
        self.assertTrue(carry(spaces, "tb-a", "tb-c"))
        self.assertEqual(shape(spaces[0]["tabs"][1]["root"]), shape(before[0]["tabs"][1]["root"]))
        self.assertEqual(ids(spaces[0]["tabs"][0]["root"]), ["p-t1"])

    def test_terminals_and_chats_stay_and_a_nested_side_pane_keeps_its_place(self) -> None:
        under = row("col", block("p-t1", 0.7, terminal="t1"), block("p-todo", 0.3, mod="todo"), kind="column")
        agent_root = row("tb-a", under, block("p-sh", terminal="t2"))
        spaces = world(agent_root, row("tb-c", block("p-chat", mod="chat")))
        self.assertTrue(carry(spaces, "tb-a", "tb-c"))
        agent, chat = spaces[0]["tabs"][0]["root"], spaces[0]["tabs"][1]["root"]
        self.assertEqual(ids(agent), ["p-t1", "p-sh"])
        self.assertEqual(shape(chat), ("column", None, [("p-chat", 0.7), ("p-todo", 0.3)]))  # under it, as it was

    def test_panes_already_in_the_tab_shown_stay_and_the_others_join_them(self) -> None:
        spaces = world(
            row("tb-a", block("p-t1", 0.5, terminal="t1"), block("p-att", 0.5, mod="attention")),
            row("tb-c", block("p-chat", 0.5, mod="chat"), block("p-desk", 0.5, mod="project-desk")),
        )
        self.assertTrue(carry(spaces, "tb-c", "tb-a"))
        self.assertEqual(ids(spaces[0]["tabs"][0]["root"]), ["p-t1", "p-att", "p-desk"])

    def test_nothing_to_carry_or_tabs_of_two_spaces_change_nothing(self) -> None:
        spaces = world(row("tb-a", block("p-t1", terminal="t1")), row("tb-c", block("p-chat", mod="chat")))
        before = copy.deepcopy(spaces)
        self.assertFalse(carry(spaces, "tb-c", "tb-a"))
        self.assertFalse(carry(spaces, "tb-c", "tb-other"))
        self.assertFalse(carry(spaces, "tb-c", "tb-c"))
        self.assertEqual(spaces, before)


CLI = Path(__file__).resolve().parents[1] / "bin" / "carry-panes.py"
# A stand-in for `hc connect`: answers doc.get from doc.json; doc.set is refused as a conflict as many
# times as conflicts.txt says, then saved to doc.json with its version bumped. Every request is logged.
FAKE_HC = """#!/usr/bin/env python3
import json, sys
from pathlib import Path
here = Path(__file__).parent
req = json.loads(sys.stdin.readline())
with open(here / "log.jsonl", "a") as log:
    log.write(json.dumps(req) + "\\n")
doc = json.loads((here / "doc.json").read_text())
if req["method"] == "doc.get":
    print(json.dumps({"jsonrpc": "2.0", "id": 1, "result": doc}))
else:
    left = int((here / "conflicts.txt").read_text())
    if left or req["params"]["version"] != doc["version"]:
        (here / "conflicts.txt").write_text(str(max(left - 1, 0)))
        doc["version"] += 1
        (here / "doc.json").write_text(json.dumps(doc))
        print(json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"message": "stale", "data": {"kind": "conflict"}}}))
    else:
        (here / "doc.json").write_text(json.dumps({"version": doc["version"] + 1, "value": req["params"]["value"]}))
        print(json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}))
"""


class Cli(unittest.TestCase):
    def run_cli(self, conflicts: int, *args: str) -> tuple[subprocess.CompletedProcess, dict, list]:
        with tempfile.TemporaryDirectory() as folder:
            here = Path(folder)
            (here / "hc").write_text(FAKE_HC, encoding="utf-8")
            (here / "hc").chmod(0o755)
            spaces = world(
                row("tb-a", block("p-t1", terminal="t1")),
                row("tb-c", block("p-chat", 0.5, mod="chat"), block("p-desk", 0.5, mod="project-desk")),
            )
            (here / "doc.json").write_text(json.dumps({"version": 7, "value": {"spaces": spaces}}), encoding="utf-8")
            (here / "conflicts.txt").write_text(str(conflicts), encoding="utf-8")
            env = {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"}
            r = subprocess.run(
                [sys.executable, str(CLI), *args], capture_output=True, text=True, env=env, timeout=60, check=False
            )
            doc = json.loads((here / "doc.json").read_text(encoding="utf-8"))
            log = [json.loads(line)["method"] for line in (here / "log.jsonl").read_text().splitlines()]
            return r, doc, log

    def test_it_writes_over_the_version_it_read_and_reads_again_after_a_conflict(self) -> None:
        r, doc, log = self.run_cli(1, "tb-c", "tb-a")
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, {"moved": True}))
        self.assertEqual(log, ["doc.get", "doc.set", "doc.get", "doc.set"])
        agent = doc["value"]["spaces"][0]["tabs"][0]["root"]
        self.assertEqual(ids(agent), ["p-t1", "p-desk"])

    def test_nothing_to_move_writes_nothing(self) -> None:
        r, _doc, log = self.run_cli(0, "tb-a", "tb-c")
        self.assertEqual((r.returncode, json.loads(r.stdout), log), (0, {"moved": False}, ["doc.get"]))

    def test_a_layout_that_keeps_changing_gives_up_and_says_so(self) -> None:
        r, doc, _log = self.run_cli(9, "tb-c", "tb-a")
        self.assertEqual(r.returncode, 1)
        self.assertIn("kept changing", r.stderr)
        self.assertEqual(ids(doc["value"]["spaces"][0]["tabs"][1]["root"]), ["p-chat", "p-desk"])  # untouched


if __name__ == "__main__":
    unittest.main()
