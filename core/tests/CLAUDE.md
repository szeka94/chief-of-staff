# core/tests

- All: `env -u MANAGER_HOME python3 -m pytest -q core/tests` (unset `MANAGER_HOME`: some scripts
  write into the home it names). One file: `python3 -m pytest -q core/tests/test_<x>.py`.
- `e2e.py` drives real Claude sessions and costs money: only when asked.
- `chat_mod/` and `attention_mod/` are node harnesses for the Herdr mods (fake gpui and herdr);
  the `test_*_mod.py` files skip without `node`.
- `golden/` holds byte-exact outputs; `support/` shared helpers; `data/`, `chat_read/` fixtures.
- Tests use made-up names only (the repo is public): owner "Ann", initiatives "shop", "blog".
- Failures that depend on the machine (time zone, a leaked env var) are worth a line in the
  change's note, not a silent skip.
