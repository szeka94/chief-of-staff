# Demo seed

`bin/demo init --dir <folder>` makes a second home for Ann's Bakehouse. The
folder must be outside your home, with an existing parent. With no `--dir`,
the command uses `COS_DEMO_DIR` or a per-user folder in the temp directory.
`bin/demo status --dir <folder>` prints the home and its place. `bin/demo rm
--dir <folder>` removes the marked folder and the outside paths it can verify.
None of these commands opens a window or starts an agent.

`seed/` is copied into the demo folder. `__DEMO_DIR__`, `__DEMO_HOME__`,
`__DEMO_KEY__` and `__ROOT_DIR__` stand for the envelope, its manager home,
its derived place key and the shared code root. In TOML and JSON the tokens
sit inside quoted strings. The manager and initiative homes link to the
framework's code rather than copy it.

In this phase, each initiative has only a read-only `notes` part. Shop has an
empty local git repository. No source connects to an account. If the place's
runtime base already exists, init makes a private hub folder and records its
device and inode in `manifest.json`; it does not create a new runtime base.
Use the same runtime environment for removal so the hub path can be verified.
