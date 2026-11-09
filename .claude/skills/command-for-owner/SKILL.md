---
name: command-for-owner
description: Hand the owner a command only they can run (a login, a password, sudo, their credentials, an interactive prompt) in a pane beside the manager that shows the command and runs it only when they press Enter. Use whenever the next step needs the owner to run something themselves.
---

# A command for the owner

They press Enter; they never copy from chat. The pane shows the command, waits for Enter (Ctrl+C
cancels), runs it, and stays open on a shell so you can read the result.

```bash
export CMD='<the command>'
herdr-app do pane.split "$(python3 -c '
import json, os
script = ("printf \"\\nFor you to run:\\n\\n    %s\\n\\n\" \"$1\"; "
          "read -r -p \"Press Enter to run it (Ctrl+C to cancel) \" _ && eval \"$1\"; exec \"${SHELL:-sh}\" -i")
print(json.dumps({"direction": "down", "argv": ["bash", "-c", script, "for-owner", os.environ["CMD"]]}))')"
```

- The split goes beside the focused pane (usually the manager). It runs nothing until they press
  Enter.
- One command per pane. For several steps, chain them with `&&` so one Enter does it.
- Tell them in one line: "the pane below has <what it does>; press Enter to run it". Say what
  you'll check afterwards.
- Afterwards, find the pane's terminal (`hc ls --json`: the newest one whose argv holds
  `for-owner`), read the result (`hc read <t>`), check it worked, then close it
  (`herdr-app do pane.close '{"pane": "<pane id>"}'`, or `hc kill <t>`).
- Never put a secret's value in the command or in chat. Commands read secrets themselves: a
  prompt, a password manager, a file.

## Your fork's own rules
If `overrides/command-for-owner.md` exists in this repo, read it now: it holds this fork's additions to this
skill, and where the two differ, it wins.
