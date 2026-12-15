# Release notes for the owner

Each release has a `N.N.N.md` here, with the same version as `core/VERSION` and its `vN.N.N`
tag. Read the notes in version order to see what changed between two versions.

Start with the fields below between `---` lines. Use `feature`, `fix`, `security` or `breaking`
for `kind`. List the ids from `core/news/` and `core/migrations/` (or `core/recommendations/`),
comma-separated. Leave a list blank when there are none. Each news id belongs to one release.

```markdown
---
version: 1.8.0
date: 2030-03-10
kind: fix
summary: Checks report missing files
news:
migrations:
---
## What changed
A check names the missing file.

## What you must do
Nothing.
```
