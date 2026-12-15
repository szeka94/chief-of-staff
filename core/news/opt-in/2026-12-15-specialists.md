---
id: specialists
for: both
title: Specialist onboarding, interfaces, and outward approvals
---
Specialists are packaged agent classes under `store/specialists/<class>/`, customized per home
through an interface and approved by the owner in two steps (class into cos, then interface per
home). Outward message patterns in a class policy stay under `ask` or `deny` by default: on pi,
the specialist drafts the message, asks in Attention, and sends only the exact draft the owner
approved.

**When to use it:** When onboarding a specialist class, building or fixing a home's interface,
or running specialist jobs.

**How to start:** The manager copies or links `core/templates/onboard-specialist/SKILL.md`
into `.claude/skills/onboard-specialist/SKILL.md` (or `store/skills/`); class templates live in
`core/templates/` (`specialist.toml`, `specialist-policy.json`, `specialist-interface.toml`,
`specialist-inputs.toml`). Initiative managers follow
`.claude/skills/initiative-manager/SPECIALISTS.md` and run
`python3 "$MANAGER_HOME/core/bin/specialist.py" check <name> <initiative>` after preparing
`$MANAGER_HOME/specialists/<name>/interface/`.

**Journal:** `HH:MM [global] news: read specialist onboarding and outward approvals`.
