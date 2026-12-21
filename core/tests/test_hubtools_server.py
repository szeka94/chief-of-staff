"""The stdio server uses the composed hub's tools."""

from __future__ import annotations

import io
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from hub import AGENT, Spool
from hubtools import Hub
from hubtools.server import Server


class ServerTests(unittest.TestCase):
    def test_lists_the_hubs_tools_without_python_handlers(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {}, clear=True):
            home = Path(tmp)
            h = Hub(home, role=AGENT, herdr=Mock(), spool=Spool(home / "hub"))
            server = Server(h, out=io.StringIO())
            result = server.handle({"id": 1, "method": "tools/list"})
            self.assertEqual(
                result["result"]["tools"],
                [{key: value for key, value in tool.items() if key != "handler"} for tool in h.tools()],
            )
            self.assertTrue(server.ready.is_set())


LIB = Path(__file__).resolve().parents[1] / "lib"

# A stand-in for the hub's wire: it takes the wire as serve_session does, answers each line, and
# before the second answer lets a child make its inherited stdin non-blocking, then does the same
# to the wire itself (as a child started before the wire moved could).
ECHO = r"""
import fcntl, os, subprocess, sys
sys.path.insert(0, sys.argv[1])
from hubtools.server import take_wire, wire_lines
read_fd, out = take_wire()
for n, line in enumerate(wire_lines(read_fd)):
    if n == 0:
        flip = "import fcntl, os; fcntl.fcntl(0, fcntl.F_SETFL, fcntl.fcntl(0, fcntl.F_GETFL) | os.O_NONBLOCK)"
        subprocess.run([sys.executable, "-c", flip], check=True)
        os.set_blocking(read_fd, False)
    out.write("echo " + line + "\n")
    out.flush()
print("ended", file=sys.stderr)
"""


class WireTests(unittest.TestCase):
    def test_a_child_making_stdin_non_blocking_does_not_end_the_hub(self):
        """12-21: the manager's hub ended right after a reply, its stdin socket made non-blocking by
        a child; the next read's EAGAIN was taken for EOF."""
        import socket
        import subprocess

        ours, theirs = socket.socketpair()
        with ours, subprocess.Popen([sys.executable, "-I", "-c", ECHO, str(LIB)], stdin=theirs,
                                    stdout=theirs, stderr=subprocess.PIPE) as proc:
            theirs.close()
            reader = ours.makefile("r", encoding="utf-8")
            for word in ("one", "two", "three"):
                ours.sendall(word.encode() + b"\n")
                self.assertEqual(reader.readline(), f"echo {word}\n")
            self.assertIsNone(proc.poll())        # still serving after the flag was set
            ours.shutdown(socket.SHUT_WR)         # a real EOF still ends it
            self.assertEqual(proc.wait(timeout=10), 0)
            err = proc.stderr.read().decode()
            reader.close()
        self.assertIn("ended", err)
        self.assertIn("made non-blocking; restored", err)

    def test_lines_split_across_reads_are_joined(self):
        r, w = os.pipe()
        os.write(w, b'{"a":\n1}\n{"b"')
        os.write(w, b":2}\n")
        os.close(w)
        from hubtools.server import wire_lines
        self.assertEqual(list(wire_lines(r)), ['{"a":', '1}', '{"b":2}'])
        os.close(r)
