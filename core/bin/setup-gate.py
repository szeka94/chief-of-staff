#!/usr/bin/env python3
"""A specialist setup's PreToolUse hook: deny an edit or a write outside its interface.

    setup-gate.py <interface>   reads the call on stdin and prints Claude Code's answer
                                (core/lib/specialists/setup_gate.py decides). It fails closed:
                                a call it can't read is denied.

The setup tab's settings run it (core/lib/hubtools/specialist_setup.py).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from specialists import setup_gate


def main(argv: list[str]) -> int:
    """Print the decision for the call on stdin; always exit 0."""
    if len(argv) != 1:
        print("usage: setup-gate.py <interface>", file=sys.stderr)
        return 2
    try:
        call = json.load(sys.stdin)
        out = setup_gate.decide(Path(argv[0]), call if isinstance(call, dict) else {})
    except (ValueError, OSError, TypeError) as exc:
        out = setup_gate.deny(f"could not read the call ({exc})")
    if out is not None:
        print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
