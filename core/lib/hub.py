"""How a session gets the hub: the `cos` MCP server (core/bin/cos-mcp.py) and its channel.

The manager and every initiative manager start with two extra Claude Code arguments:

    --mcp-config={"mcpServers": {"cos": {"command": "python3", "args": [<cos-mcp.py>, "--home", <home>]}}}
    --dangerously-load-development-channels=server:cos

The first gives the session the hub's tools; `--home` tells the server whose session it is (the
manager's home, or an initiative manager's `initiatives/<i>/`). The second lets the server push a
message into the session, so a report or a task wakes it the moment it is sent (Claude Code
channels, a research preview: it needs a claude.ai login, and -p ignores it).

Both are written with `=`. Each option takes a list, and Herdr appends a tab's first message to
its argv: written `--option value`, the option would take that message as one more value.

The channels option shows a warning when the session starts; its default answer goes on, so one
Enter passes it (herdr.pass_channels_warning, `hub.py confirm <terminal>`).

    python3 core/lib/hub.py args <home>        the two arguments, one per line (for bin/manager)
    python3 core/lib/hub.py confirm <terminal> pass the warning in that Herdr terminal

Python 3.9+, standard library only.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import List

SERVER = "cos"
CODE = Path(__file__).resolve().parents[2]
CONFIRM_WAIT = 30        # seconds a new session has to show the warning


def claude_args(home: Path) -> List[str]:
    config = {"mcpServers": {SERVER: {"command": "python3",
                                      "args": [str(CODE / "core" / "bin" / "cos-mcp.py"), "--home", str(home)]}}}
    return ["--mcp-config=" + json.dumps(config, separators=(",", ":"), ensure_ascii=False),
            f"--dangerously-load-development-channels=server:{SERVER}"]


def main(argv: List[str]) -> int:
    if len(argv) == 2 and argv[0] == "args":
        print("\n".join(claude_args(Path(argv[1]).resolve())))
        return 0
    if len(argv) == 2 and argv[0] == "confirm":
        sys.path.insert(0, str(CODE / "core" / "lib"))
        from herdr import Herdr, pass_channels_warning
        result = pass_channels_warning(Herdr(), argv[1], CONFIRM_WAIT, time.sleep, time.monotonic)
        if result == "trust":
            print(f"hub: {argv[1]} asks whether to trust its folder; that answer is the owner's", file=sys.stderr)
        return 0 if result == "passed" else 1
    print("usage: hub.py args <home> | hub.py confirm <terminal>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
