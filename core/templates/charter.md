# {{Initiative}}

<!-- Stable facts; changes rarely. What is happening now goes in state.md. -->

## What and why
What it is, who it is for, and {{owner}}'s role in it. Kind: {{kind}} (codebase, client, marketing,
or anything else).

## Goals
Direction; changes rarely. Use it to judge what is worth doing, and to say no. This week's issues go
in state.md.
- {{goal: two or three lines on where the initiative is going}}

## Where things are
<!-- Keep the lines that apply; a client account or a marketing push may have none of the code ones. -->
- Its own folder: `{{path}}` (sees these notes as `.manager/`), or none: agents work in this folder
- Repo: `{{owner/repo}}` → `{{base}}` · board: {{board}} · ticket format: {{where its conventions live}}
- How an agent starts here: `cos run {{name}}` for its parts, the hub's `open_agent` for the rest,
  both through the `launcher` in `initiative.toml` (`{{launcher}}`) · envs: {{local / staging / production}}
- Its CLI, if any: `{{cli}}` · its own memory: {{its CLAUDE.md and agent memory}}
- Documents, drives, accounts: {{where the rest lives}}

## Who decides
Who merges, who releases, what the manager may do alone here.

## Hard limits
Initiative rules that beat any global principle, each with its reason.

## People
Who is who on this initiative, and anything to be careful about.
