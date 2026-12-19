---
id: split-install
for: manager
title: Setup can use a home apart from the framework
---
The `install` skill works in a separate home scaffolded by `cos install`.
The framework is behind the home's `core/` link. Setup only commits if the home itself
is a git worktree root; it never creates a repository.

**When to use it:** Only when setting up a new home. Combined homes follow the newer `migrate-install` skill.

**How to start:** In the new home, `cos install` opens the setup interview unless asked to
scaffold only. Follow the `install` skill there; do not rerun it for an existing manager.
