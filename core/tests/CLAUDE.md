# core/tests

- All: `python3 -m pytest -q core/tests`. One file: `python3 -m pytest -q core/tests/test_<x>.py`.
- `conftest.py` isolates every run: `HERDR_APP_HOME`, `XDG_STATE_HOME` and `XDG_RUNTIME_DIR` point
  into a temporary folder, the session's own variables (`MANAGER_HOME`, `CLAUDE*`, `COS_*`, `HC_*`,
  `HERDR_*`) are dropped, and an audit hook fails a test that writes under the live ones. A test that
  needs one of them sets it itself. `test__isolation.py` does the same for `unittest discover`.
- `e2e.py` drives real Claude sessions and costs money: only when asked.
- `chat_mod/`, `attention_mod/` and `manager_chip/` are node harnesses for the Herdr mods (fake
  gpui and herdr); their tests (`test_*_mod.py`, `test_manager_chip.py`) skip without `node`.
- `golden/` holds byte-exact outputs; `support/` shared helpers; `data/`, `chat_read/` fixtures.
- Tests use made-up names only (the repo is public): owner "Ann", initiatives "shop", "blog".
- Failures that depend on the machine (time zone, a leaked env var) are worth a line in the
  change's note, not a silent skip.
