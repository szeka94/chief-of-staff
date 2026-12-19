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
  `dispatchers/`, `asks/`, `attention/`, `inbox/`, `playbook.md`, `skills/`, `launchers/`, `store/`, `owner/`, `.signals/`,
  `.cos/`). Don't add files under those names.
- A change to what an installed manager is made from goes in `core/templates/`; an existing fork
  doesn't get it by pulling (GUIDE section 11).

## Code

- Python 3.9 or newer, standard library only, `from __future__ import annotations`. Match the
  files around you: short docstrings that say why, plain words.
- Tests: `python3 -m unittest discover -s core/tests` (pytest works too:
  `python3 -m pytest -q core/tests`). Either run is kept away from your live setup by itself: the
  Herdr home, state, hub spool and manager home point into a temporary folder, a session's own
  variables are dropped, and a write under the real ones fails the test (`core/tests/conftest.py`).
  A single file under plain unittest is not isolated: run it with pytest.
- `core/tests/e2e.py` is the end-to-end test: it runs the setup and talks to the manager in real
  Claude sessions. It costs a few dollars and takes minutes: run it only when asked.
- `DEBUG=1 ./bin/manager` rehearses the setup in a throwaway sandbox outside your HOME.
- To see what agents and Herdr did at run time: [DEBUGGING.md](DEBUGGING.md) (`cos logs`). `core/herdr/`,
  `core/lib/` and `core/tests/` each have a short `CLAUDE.md` with their tests and docs.

## The quality bar

With Ruff and mypy (`<2`, for Python 3.9) on `PATH`, run from the clone:

```sh
python3 tools/quality/check.py --base <commit>
```

Use the commit your change started from. New files must pass the full lint and format checks;
new library files also pass strict typing. Old files may not get worse, and added lines must be
clean. The check includes untracked files and needs no network.

## Trying a Herdr mod live

The Attention panel (`core/herdr/attention/`) runs in the owner's Herdr window, from memory, with
the CLI of the home its link points to. A clone you work in is not a manager's home: its CLI
refuses to read a list there (no `manager.toml`), so a mod linked to it shows "unknown".

- `herdr-app check core/herdr/attention` first: it loads and draws the mod without the window.
- Try it in a space of your own with a test queue, which leaves the link alone: open the section
  as a pane, `herdr-app do pane.split '{"direction": "right", "mod": "attention", "props": {"part":
  "sidebar", "queue": "/tmp/q"}}'`, and raise items into it with `python3 core/bin/attention.py
  --queue /tmp/q raise`. It runs the code the link points to. Mod commands (`herdr-app do
  attention.toggle`, `.next`, `.discuss`, `.close`) reach only the copies Herdr draws, so keep that
  space shown while you drive it. In a pane the section counts as an Attention pane itself (a pane
  doesn't say its props), so give it a name and leave it out of `attentionPanes()` in your copy.
- To try your own code without touching the owner's panel, run a copy under another name:
  `mods/attention-dev` linking to a folder `<x>/core/herdr/attention` with your `main.js` (its
  `NAME` set to `attention-dev`) and a `<x>/core/bin/attention.py` that runs your clone's CLI. Stand
  plain shells in for agents (`hc label <t> cos=1 cos.role=other`), never a Claude session, and
  point the copy's hub spool at a folder of your own so no message reaches a real agent. Linking the
  `attention` mod itself to your clone (`python3 core/bin/attention.py install-mod` there) also
  works, but only while you look: the owner's section and pane say "unknown" meanwhile.
- Before you stop, link it back from the manager's home, `python3 <manager home>/core/bin/attention.py
  install-mod` (it relinks and reloads), then check `install-mod --check` there, `herdr-app status`
  (no errors) and `herdr-app shot` (the section shows the count).
- Never remove a clone or worktree that the mod still links into: Herdr keeps running the old
  code until something reloads it, then the panel is gone. The `attention_health` source tells the
  manager about a link outside its home.
- Changed what the mod needs of the CLI (a new command, a new field)? Raise `PROTOCOL` in
  `core/lib/attention.py` and in `main.js` together (a test checks they match): a panel and a CLI
  from different releases then say so in plain words instead of failing on an argument.

## Public repo

Anything you write here is public. Use made-up names only: the owner "Ann", initiatives "shop",
"blog", "acme". No real person, company, host, IP address, e-mail or path under a real home folder,
in code, tests, docs or commit messages.

Before you push, run the guard on what the push makes public:

```sh
python3 core/bin/private-guard.py --home <home> [--text pr.md] <repo> origin/main...HEAD
```

It reads the added lines, the paths, every commit message in the range, the branch name and each
`--text` file (write the PR's title and body to one first). What is private comes from
`private-guard.txt` in the home (an initiative home, one name per line, never shipped), the
manager's initiative names other than the home's own, and built-in patterns: private and tailnet
addresses, `*.ts.net` hosts, `/home/<user>` paths, e-mail addresses. Hits print as
`<file>:<line> <check>`, never the text itself. Exit 1 means rewrite them with made-up names; 2
means the guard could not run (`--help` has the rest).

## Changes

- Branch from `vision` and open your pull request into `vision`. Test the change and try it
  against a local installation when it changes how sessions run. The maintainers decide what
  moves into `main`. Use the installation's normal sync and session launcher to load new hub
  tools or startup instructions after the change lands.
- Commit subjects are "Area: sentence" (`Hub: a question is delivered, not filed`), the area
  being the part you changed: `Hub`, `cos`, `Docs`, `Install`, `Signals`, …
- Docs in the existing voice: plain, short sentences, no marketing.
- A change an owner must act on to benefit (a source to turn on, a setting, a skill) also gets an
  `ask` step in `core/migrations/`, listed under `migrations:` in the release's note in
  `core/releases/`, in the same pull request: see their READMEs. A fix that works as soon as it is
  pulled needs none.
- A change to how the agents should work (a new hub tool, a new or changed skill, a new way to do
  something) also gets a note in `core/news/`, in the same pull request, so running managers and
  initiative managers hear about it: see its README.
