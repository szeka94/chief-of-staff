# Contributing

This is for changing the framework itself, in a clone with no `.claude/settings.json` (a clone
that has one is someone's installed manager). How the system works: [GUIDE.md](GUIDE.md).

## Layout

- **Upstream's files** are everything this repo ships: `README.md`, `CLAUDE.md`, `docs/`,
  `bin/manager`, `core/` (scripts, libraries, default sources, templates, tests) and the core
  skills in `.claude/skills/`. Change these here.
- **A fork's own files** are never shipped, so pulls stay clean: the list is `FORK_LOCAL` in
  `bin/manager` (`mission.md`, `state.md`, `journal.md`, `TODO.md`, `IDEAS.md`, `manager.toml`,
  `.claude/settings.json`, and `initiatives/`, `reports/`, `archive/`, `briefings/`, `sources/`,
  `dispatchers/`, `asks/`, `attention/`, `inbox/`, `overrides/`, `.signals/`). Don't add files
  under those names.
- A change to what an installed manager is made from goes in `core/templates/`; an existing fork
  doesn't get it by pulling (GUIDE section 11).

## Code

- Python 3.9 or newer, standard library only, `from __future__ import annotations`. Match the
  files around you: short docstrings that say why, plain words.
- Tests: `env -u MANAGER_HOME python3 -m unittest discover -s core/tests` (pytest works too:
  `python3 -m pytest -q core/tests`). Unset `MANAGER_HOME` when your shell has it: some scripts
  write into the home it names.
- `core/tests/e2e.py` is the end-to-end test: it runs the setup and talks to the manager in real
  Claude sessions. It costs a few dollars and takes minutes: run it only when asked.
- `DEBUG=1 ./bin/manager` rehearses the setup in a throwaway sandbox outside your HOME.

## Public repo

Anything you write here is public. Use made-up names only: the owner "Ann", initiatives "shop",
"blog", "acme". No real person, company, host, IP address, e-mail or path under a real home folder,
in code, tests, docs or commit messages.

## Changes

- A branch off `main` and a pull request into it. Never push to `main`.
- Commit subjects are "Area: sentence" (`Hub: a question is delivered, not filed`), the area
  being the part you changed: `Hub`, `cos`, `Docs`, `Install`, `Signals`, …
- Docs in the existing voice: plain, short sentences, no marketing.
- A change an owner must act on to benefit (a source to turn on, a setting, a skill) also gets a
  file in `core/recommendations/`, in the same pull request: see its README. A fix that works as
  soon as it is pulled needs none.
- A change to how the agents should work (a new hub tool, a new or changed skill, a new way to do
  something) also gets a note in `core/news/`, in the same pull request, so running managers and
  initiative managers hear about it: see its README.
