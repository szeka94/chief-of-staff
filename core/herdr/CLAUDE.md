# core/herdr: the Herdr mods (Attention panel, chat window, space view, doc viewer, manager chip, Initiatives list, TODO pane, Specialists section)

Each folder is a Herdr mod: JavaScript on gpui-kit, not a DOM. `~/.config/herdr-app/mods/<name>`
links here, and **Herdr reloads a mod the moment a file in it is saved**: in an installed manager's
home, an edit here changes the owner's live window at once. Work in a clone, or a copy under
another mod name (CONTRIBUTING.md, "Trying a Herdr mod live").

- The API: `~/.config/herdr-app/AGENTS.md` (sections "Mods", "UI", "The `herdr` module", "Check
  before you finish"); types in `herdr.d.ts` and `gpui-kit.d.ts` there, the truth over memory.
  `herdr-app commands` lists every window command.
- Check every change: `herdr-app check core/herdr/<mod>` (loads and draws it once), then
  `herdr-app status` (no `errors`) and `herdr-app shot` to see it.
- Link and reload: `python3 core/bin/attention.py install-mod`, `python3 core/bin/chat.py
  install-mod` (`--check` changes nothing).
- Tests: node harnesses in `core/tests/chat_mod/`, `core/tests/attention_mod/`, `core/tests/todo_mod/` and
  `core/tests/manager_chip/` (fake gpui and herdr; `sidebar.mjs` for the Initiatives list,
  `specialists.mjs` for the Specialists section), driven by `test_chat_mod.py`,
  `test_space_view.py`, `test_attention_mod.py`, `test_manager_chip.py`, `test_sidebar.py`,
  `test_todo_mod.py`, `test_specialists_mod.py`.
  `python3 -m pytest -q core/tests/test_chat_mod.py`.
- Design: `docs/design/chat.md`, `docs/design/views.md`, `docs/design/attention.md`,
  `docs/design/manager-start.md`, `docs/design/todo.md`. A change to what a mod asks of its
  CLI raises the `PROTOCOL` on both sides.
- Debugging: `docs/DEBUGGING.md`; `cos logs --only-herdr` has terminal events and window errors.
  The `herdr-mod` skill has the steps.
