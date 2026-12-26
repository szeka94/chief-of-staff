---
name: command-for-owner
description: Hand the owner a command only they can run (a login, a password, sudo, their credentials, an interactive prompt) in a pane beside the manager that shows the command and runs it only when they press Enter. Use whenever the next step needs the owner to run something themselves.
---

# A command for the owner

They press Enter; they never copy from chat. The pane runs `core/bin/for-owner.py`: it shows the
command, waits for Enter (Ctrl+C cancels), runs it, and tells you how it went through the signal
watch. Then it stays open on a shell.

```bash
python3 "${MANAGER_HOME:-$PWD}/core/bin/for-owner.py" \
  --home "${MANAGER_HOME:-$PWD}" --open '<the command>'
```

- Run this from your registered manager or initiative manager terminal. The helper uses that
  terminal's pane even if Herdr is showing another tab or space. Pass your own manager home so
  the result goes to your watch.
- Tell the owner to press Enter only after the helper prints the verified space, tab, pane and
  terminal IDs. Keep those IDs for follow-up. If verification fails, inspect the reported
  terminal before retrying, since Herdr may already have created a pane.
- The command runs with the owner's login PATH, then yours, so it finds the programs both of you
  find. When a program it names is on neither, the helper opens no pane and says which word: give
  its full path. Their aliases and shell functions don't work here.
- One command per pane. For several steps, chain them with `&&` so one Enter does it.
- Tell them in one line: "the pane in <manager tab> has <what it does>. Press Enter to run it". Say what
  you'll check afterwards. Don't ask them to tell you when it's done: you'll hear.
- The hub queues the result as an owner command signal.
- `cos restart` and `cos stop` leave a waiting pane open, in a tab called `<your tab> · still open`. After
  a restart a `still_open` signal names it: point the owner there, and don't open the command again.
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
3. Check that the recorded pane still contains the recorded terminal, then close that pane.
   Use `hc read <terminal>` if the tail isn't enough.
4. Tell the owner in one line how it went and what happens next; journal it (`owner_command`).
