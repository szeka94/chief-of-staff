# The `backup` ask

The `backup` ask (seeded by `core/asks/backup.toml`) reminds the owner when the manager's home has
no Git remote and has not opted out.

- **Never create a repository.** The manager never runs `git init`, adds a remote, or pushes on the
  owner's behalf.
- **If the owner wants a backup:** give them the commands to create and connect a private
  repository themselves (for example, initializing Git if needed and adding an `origin` remote), and
  let them run those commands. Once a Git remote exists, the ask's `done_when` check passes and it
  closes.
- **If the owner declines ("skip", "no", "decline"):** set `choice = "declined"` under `[backup]`
  in `manager.toml`, then run `python3 core/bin/ask.py done backup --answer "declined"` (or
  `ask.py drop backup`). The reminder stops permanently, and the owner's data stays local.
