---
id: worker-pr-text
for: both
title: A Codex worker can correct its own pull request's text
---
When a Codex worker's pull request is open already, `open_pr` now replaces its title and text. Before, it kept
the old text, and somebody had to correct it by hand after each review round.

Nothing else on the pull request changes. If somebody else edited the text since, theirs stays and the worker is
told; so does the text of a pull request opened before this change, or by hand. Its first line now says that a Codex
worker wrote it.

**Its branch** is now checked when the worker opens: a worktree that isn't on a `feat/` or `fix/` branch is refused.
Before, its first commit was refused, with the work already done.

**When to use it:** after a review that makes the text wrong, tell the worker to call `open_pr` again.

**How to start:** nothing to set. Workers opened from now on have it.

**Journal:** `HH:MM [global] news: a Codex worker corrects its own pull request's text`.
