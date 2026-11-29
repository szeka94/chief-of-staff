---
name: command-for-owner
description: Hand the owner a command only they can run (a login, a password, sudo, their credentials, an interactive prompt) in a pane beside the manager that shows the command and runs it only when they press Enter. Use whenever the next step needs the owner to run something themselves.
---

# A command for the owner

They press Enter; they never copy from chat. The pane runs `core/bin/for-owner.py`: it shows the
command, waits for Enter (Ctrl+C cancels), runs it, and tells you how it went through the signal
watch. Then it stays open on a shell.

```bash
export CMD='<the command>'
herdr-app do pane.split "$(python3 -c '
import json, os
home = os.environ.get("MANAGER_HOME") or os.getcwd()
print(json.dumps({"direction": "down", "argv": ["python3", os.path.join(home, "core/bin/for-owner.py"), "--home", home, os.environ["CMD"]]}))')"
```

- `--home` is where the result returns: your `$MANAGER_HOME`, or this folder when it isn't set
  (the manager, which runs in its home). Always pass it: the new pane does not inherit your
  environment, and without it an initiative manager's result lands in the manager's watch.
- The split goes beside the focused pane (usually the manager). It runs nothing until they press
  Enter.
- One command per pane. For several steps, chain them with `&&` so one Enter does it.
- Tell them in one line: "the pane below has <what it does>; press Enter to run it". Say what
  you'll check afterwards. Don't ask them to tell you when it's done: you'll hear.
- **The watch must be armed** (the `signals` skill): the result reaches you through it. Arm it
  now if it isn't running.
- Never put a secret's value in the command or in chat. Commands read secrets themselves: a
  prompt, a password manager, a file.

## The result comes back as a signal

Within about a minute of the command ending (or of the owner cancelling), the watch wakes you with
one line:

```
IMPORTANT owner_command: ran `<command>`: exit 0 after 12 s; last line: … → read .signals/for-owner/<id>.txt, …
IMPORTANT owner_command: `<command>` was not run: cancelled with Ctrl+C → read .signals/for-owner/<id>.txt, …
```

Every outcome sends one: it ran (with its exit code), it failed, Enter never came (Ctrl+C, end of
input, the pane closed), or the runner itself broke. The record it names holds the command, start
and end, whether it ran and why not, the exit code and the last 20 lines of output, with
secret-looking values redacted.

1. Read the record. Check the command did what was needed (the next step works), not just exit 0.
2. Failed or not run: work out why from the tail. Hand a fixed command in a new pane, or tell the
   owner in one line what's in the way.
3. Close the pane: find its terminal (`hc ls --json`: the newest one whose argv holds
   `for-owner`), then `herdr-app do pane.close '{"pane": "<pane id>"}'`, or `hc kill <t>`.
   `hc read <t>` still shows the whole screen if the tail isn't enough.
4. Tell the owner in one line how it went and what happens next; journal it (`owner_command`).

## Your fork's own rules
If `overrides/command-for-owner.md` exists in this repo, read it now: it holds this fork's additions to this
skill, and where the two differ, it wins.
