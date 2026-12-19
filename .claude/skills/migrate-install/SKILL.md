---
name: migrate-install
description: Guide the owner of a combined chief-of-staff installation through a reversible move to a separate private manager home. Use when startup detects a legacy portfolio or the owner requests migration.
---

# Move to a separate manager home

Pause normal startup, including the briefing, journal and agent launches. Explain the change
in plain language. The new installation keeps the framework in its own checkout and private
records in a separate folder. Updates happen in the checkout. The manager and all initiatives
share that code. The owner can keep the same manager path and project links. No files have
been moved by detection.

Give the owner the complete plan below with actual, quoted paths. Explain what needs review
before the switch. Detection authorizes advice only. Do not move files, stop sessions, start
agents or change machine settings without the owner's direction. Never publish private data.

## 1. Check the current manager and prepare the framework

Use the portfolio's physical path, never an initiative folder or a symlink alias. Run
`python3 core/bin/cos.py layout --home "$PWD"` from the portfolio if its CLI supports this command.
Otherwise use the clean checkout below. For `split`, stop here
and use the wiring check below if needed. For `uninstalled`, use the README setup. A damaged
stamp or broken link needs inspection and repair before proceeding.

Use a separate, clean checkout of the release that includes this skill. Substitute the owner's
paths and release branch in this example. Clone only if the checkout doesn't already exist.
Keep all three directories separate, on private storage, outside project repositories.

```bash
manager="$HOME/manager"
code="$HOME/chief-of-staff"
backup="$HOME/manager.before-split"
git clone --branch vision https://github.com/szeka94/chief-of-staff "$code"
python3 "$code/core/bin/cos.py" layout --home "$manager" --plan
git -C "$manager" status --short --untracked-files=normal
git -C "$manager" worktree list
```

Confirm the layout says `legacy`. The read-only plan lists what will be copied and what needs
separate review. If the check fails, address it before scheduling downtime. Skip Git checks
for a non-Git home. Check disk space for another copy and verify an independent private backup
including hidden, ignored and untracked files. Inventory local changes in `core/`, `docs/`, `bin/manager`, shipped skills, hooks and
custom launchers, including **committed** differences from the framework. Review private
agent settings such as `.agents/`, `.codex/` and `.mcp.json` separately. Keep tokens out of
the transcript. Identify dependencies
on private code before switching. Plan how to port them to private launchers, playbooks or
`skills/{add,extend,replace}/`. Keep the old Git history private. Resolve linked Git worktrees,
mounts, nested checkouts and symlinked configuration directories separately before a rename.

## 2. Switch offline, keeping the original path

Agree on downtime. Have the owner close the manager, initiative managers and workers and pause
scheduled writers, signal services and sync jobs. Include this session. Give them the commands
before they close it. Use a separate terminal outside the manager folder. Keep the same shell
variables as above. Stop on any failure. The backup name must be unused.

```bash
(
  set -eu
  cd "$code"
  unset MANAGER_HOME
  test -d "$manager" && test ! -L "$manager" || exit 1
  test ! -e "$backup" && test ! -L "$backup" || exit 1
  test "$(python3 core/bin/cos.py layout --home "$manager")" = legacy
  mv "$manager" "$backup"
  python3 core/bin/cos.py install --home "$manager" --from-legacy "$backup"
)
```

The importer requires a fresh destination and regular `mission.md` and `.claude/settings.json`
files in the backup. It copies records, initiatives, owner settings, private skills, launchers,
custom bin commands and queued signal data, preserving links. It creates fresh framework links
and a layout 2 stamp without running the interview. It leaves the old checkout and Git history
in the backup. Review every listed omission, including custom top-level files, local config
and changes to built-in skills. Restore missing private items one by one after checking for
conflicts. Never copy the whole checkout over the home or write through its framework links.

## 3. Verify before resuming

Run these from the new home. Review pending changes before applying them. Resolve any
playbook conflicts in the new home using the backup. Never discard either version.

```bash
(
  set -eu
  cd "$manager"
  unset MANAGER_HOME
  ./bin/cos layout
  ./bin/cos version
  ./bin/cos wire --in-install-only --check
  ./bin/cos migrate --dry-run
)
```

After reviewing the preview, continue in the same terminal.

```bash
(
  set -eu
  cd "$manager"
  unset MANAGER_HOME
  ./bin/cos migrate
  ./bin/cos check
  ./bin/cos context
)
```

Expect `split`, layout 2, the selected code and home paths, passing checks and normal startup
instructions. Keep context output private. Compare records, signal queues, project links and
each initiative's `manager.toml` parent with the original. From the home, check `./bin/cos context <initiative>`
for each initiative manager. Verify custom launchers, hooks, scheduled jobs and PATH shortcuts
target the new home. Inspect machine wiring with `./bin/cos wire --check` for a primary home.
Repair only agreed integrations. A keyed home uses its own prefix or `--in-install-only`.

If desired, initialize a separate **private** Git repository in the home. Review ignore rules,
stage only intended paths and keep secrets, runtime data and `.cos/root` out of Git. The old
repository remains in the backup. Once verified, have the owner launch `"$manager/bin/manager"`
or their usual fleet launcher, check the briefing and resume paused jobs. Keep the backup.

## Roll back

On failure leave writers stopped. From outside the home, verify the backup and preserve any
new files. If a new home exists, rename it to an unused sibling first. Then restore the old
folder. For example, with the same variables, after checking the paths:

```bash
(
  set -eu
  cd "$code"
  test -d "$backup" && test ! -L "$backup" || exit 1
  failed="$manager.failed-split"
  test ! -e "$failed" && test ! -L "$failed" || exit 1
  if test -e "$manager"; then mv "$manager" "$failed"; fi
  test ! -L "$manager"
  mv "$backup" "$manager"
)
```

Undo any shortcut or scheduler changes separately. Restoring a combined checkout with the
new launcher brings this guide back. Use the previous working framework revision for normal
operation until the migration issue is resolved.
