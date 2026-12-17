# core/lib and core/bin: the framework's Python

Python 3.9+, standard library only, `from __future__ import annotations`; scripts in `core/bin/`
put `core/lib` on the path and stay thin. Rules, tests and the quality bar: `docs/CONTRIBUTING.md`.
Layers (model, store, logic, service) are checked by `core/tests/test_architecture.py`: a new
package module goes in its map there.

Where each part is explained, and its tests (`core/tests/test_<part>*.py`):

| Code | Design | Tests |
|---|---|---|
| `hub.py`, `hubtools/` (the cos MCP server) | GUIDE section 14 | `test_hub*`, `test_hubtools*` |
| `bus/`, `message_*.py`, `watch.py` (signals) | `docs/design/signals-bus.md`, GUIDE 8 | `test_bus_*`, `test_signals*` |
| `attention.py`, `dispatch.py` | `docs/design/attention.md`, `attention-dispatch.md` | `test_attention*` |
| `chat/` (the chat window's CLI) | `docs/design/chat.md` | `test_chat_*` |
| `harness.py`, `pi/`, `policy*.py` (`_limits` never-list, `_paths` folders, `_git`, `_deny`), `shell_split.py` | `docs/design/pi-harness.md` | `test_pi_*`, `test_harness*`, `test_policy*` |
| `commands/` (`cos <command>`), `release/` | `docs/design/cos-cli.md` | `test_commands_*`, `test_release_*` |
| `debug_trace.py`, `core/bin/cos-trace.py` | `docs/DEBUGGING.md` | `test_debug_trace.py` |

Run: `python3 -m pytest -q core/tests/<file>`. When something misbehaves at
run time, start from `docs/DEBUGGING.md` (`cos logs`) before reading code; the `debug-cos` skill
has the order.
