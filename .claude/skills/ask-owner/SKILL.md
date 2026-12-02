---
name: ask-owner
description: Questions the manager keeps for the owner until they are answered (asks/, core/bin/ask.py), and the owner's secrets manager (manager.toml [secrets], core/bin/secret.py). Use for `ask_owner`, `ask_owner_due`, `ask_owner_closed` and `secrets_no_session` lines, at every briefing, when the owner replies to a question ("later", "done", "skip", or an answer), when you need an answer that can wait for the briefing, and before anything reads a secret.
---

# Asking the owner

Some answers can wait for the briefing but must never be forgotten: which secrets manager the
owner uses, a board the setup skipped, where invoices go. Each is one git-tracked file,
`asks/<id>.toml` (its fields are in `core/lib/asks.py`). `core/bin/ask.py` changes them, and the
`ask_owner` source (a core default) brings at most two a day into the briefing. A question that
blocks work now is not an ask: ask it now.

## Adding one

```bash
python3 core/bin/ask.py add --question "<one line>" --recommended "<your answer>" \
  --record-to "<file and section the answer goes to>" --why "<why you need it>" \
  --done-when '<shell check, run from the repo root, exit 0 once the answer is saved>'
```

- `--done-when` is what makes "done" mean the answer is recorded, not just said:
  `grep -q '^- \*\*Board:\*\*' initiatives/<i>/charter.md`. With one, the ask also closes itself
  as soon as the answer appears there, whoever wrote it.
- Commit `asks/<id>.toml` by explicit path, and journal it.
- `python3 core/bin/ask.py list` shows every open ask and where it stands.

## The lines

All info: they ride into the next briefing and never interrupt.

```
INFO ask_owner: <id>: <question> · recommended: <answer> → put it under Questions for you …
INFO ask_owner_due: <id>: <question> · recommended: <answer> → …          (a snooze ended)
INFO ask_owner_due: <id>: <question> · snoozed 3 times: ask whether to drop it · recommended: …
INFO ask_owner_closed: <id>: answered, its check passes; moved to asks/closed/ → …
```

Keep `ask_owner` and `ask_owner_due` for the briefing. For `ask_owner_closed`, journal it. The
source writes to the ask files (it stamps `surfaced` when a question goes out, and moves an
answered one to `asks/closed/`), so commit `asks/` with the journal entry.

## In the briefing: "Questions for you"

After the decisions waiting on the owner, at most two questions, each with your recommendation:

```
**Questions for you**
1. <question> ➡️ <recommended answer>. <why, in a few words>
2. <question> ➡️ <recommended answer>. <why>
Say yes to take the recommendation, give your own answer, or say "later" or "skip".
```

- Only the asks that came in as lines (the source already holds the two-a-day limit). Never more
  than two in one briefing.
- Check the recommendation is still right before you show it. For the secrets-manager ask, detect
  first (below) and recommend what you found.

## The owner's reply

| They say | You do |
|---|---|
| An answer, or yes to the recommendation | Save it where `record_to` says (the `memory-routing` skill picks the section), then `python3 core/bin/ask.py done <id> --answer "<a few words>"`. If it refuses, its check still fails: fix the record until it passes. |
| "later", "not now" | `python3 core/bin/ask.py snooze <id>` (3 days). "next week": `7d`; a date: `--until YYYY-MM-DD`. |
| Nothing, by the next briefing | Snooze it the same way: silence is "later". |
| "skip", "drop", "never" | `python3 core/bin/ask.py drop <id>` |
| "keep it", after the line asked whether to drop it | Snooze it again. |

Then journal `HH:MM [global] ask <id>: <outcome>` and commit `asks/` and whatever you changed, by
explicit path. An ask is not a todo: nothing goes in `TODO.md` for it.

**A recommendation** (origin `recommend`, made by the `recommend` source: an initiative that could
use an initiative manager, an initiative manager with no start-up rules yet, or an improvement a
release added, from `core/recommendations/`) is answered the same way. Yes
means doing what its recommended answer says. Its check closes it once that is done, so don't mark
it `done` by hand. A "skip" is final: the same recommendation is never made again.

## The secrets manager

`manager.toml [secrets]` (git-tracked, value-free; template `core/templates/manager.toml`) says
which provider (infisical, 1password, doppler, bitwarden, none), its server, the folder its CLI is
linked from, the default environment, how agents get access, and the owner's login command.

- **Reading a value**, for you, an agent or a script: only into the process that needs it.
  `VAR="$(python3 core/bin/secret.py get NAME [--path P] [--env E])"`, or
  `python3 core/bin/secret.py run -- <command>`; a source uses `from secret import get`. Never
  print a value, and never put one in chat, a file, a brief, a commit or a signal.
- **The secrets-manager ask** (a core default, seeded at install): detect first,
  `command -v infisical op doppler bw`, and look for `.infisical.json` or `.infisical.yaml` in
  the initiatives' folders. Recommend what you found ("none for now" if nothing). On an answer,
  copy the template to `manager.toml` and fill it (`none` is an answer too), then
  `python3 core/bin/secret.py provider` must print it, and `ask.py done secrets-manager`.
- An initiative whose secrets live elsewhere says so in one `Secrets:` line in its charter; its
  agents use that provider's own CLI there.

## secrets_no_session

```
IMPORTANT secrets_no_session: infisical: no login session; MAIL_PASSWORD could not be read → open a command-for-owner pane with `infisical login` …
```

Something (an agent, a source, you) needed a secret and there is no login. `secret.py` sends one
line per outage, again after an hour if there's still no session.

1. If a login pane is already open for it, don't open another one. Otherwise hand the login
   command from the line to the owner with the `command-for-owner` skill, and tell them in one
   line: "the pane below logs you in to <provider>; press Enter".
2. When its `owner_command` line comes back with exit 0, check
   `python3 core/bin/secret.py session` exits 0.
3. Tell whoever was waiting: an agent's tab (`hc send`), or nothing for a source (it reads again
   on its next poll). Journal it.

## Your fork's own rules
If `overrides/ask-owner.md` exists in this repo, read it now: it holds this fork's additions to this
skill, and where the two differ, it wins.
