# chief-of-staff

**One AI manager for everything you run. Your agents do the work; you only see what needs you.**

![Attention: items land in one list, Discuss brings the agent below the item, it updates the item, you answer, and the manager relays it](docs/media/attention-demo.gif)

*Attention, in 30 seconds. The agents in this demo are scripted. [The 80-second version, with sound](https://github.com/szeka94/chief-of-staff/releases/download/media/attention-demo.mp4).*

## Who it's for
You run several things at once (a product, client work, the back office) and you already use AI
agents for them. The agents aren't the bottleneck any more; your attention is. chief-of-staff is the
manager between you and them: it keeps the picture, starts and follows the work, and brings you
only the decisions that are yours.

It is real: its author runs nine initiatives on it every day, from a product to client work to the
back office.

It is not a framework for building agents. It's a manager for the agents you already run.

## How it works

The [architecture overview](docs/ARCHITECTURE.md) traces a delegated task through the hub,
compares Claude Code, Codex and Pi, and lists remaining technical debt.

```
                you
                 │  one conversation, one morning briefing, one Attention list
                 ▼
            the manager ─── holds the picture across everything you run
           ┌─────┴──────┐
           ▼            ▼
   initiative manager   initiative manager      one per initiative that needs a day of attention
     │     │     │        │     │
   agent agent agent    agent agent             each in its own tab, on its own task
```

A day with it:
- **Morning:** one message says where everything stands, what moved overnight, and what waits on you.
- **During the day:** anything that needs you lands in the **Attention** list: a merge, a question,
  a review. Open one beside your work, ask the agent that raised it about it (Discuss), answer with
  one click.
- **Then it carries on:** your answer goes back to the agent through its manager, and the work
  continues without you.
- **Everything else stays quiet.** It acts on signals (calendar, email, boards, CI) instead of
  waiting to be asked, and interrupts only for what matters.

## What it won't do without you
- **Production:** nothing that changes it without your yes.
- **Anything that reaches people outside:** emails, messages, public comments. It drafts; you send.
- **Merges:** only what your merge policy allows; the rest is one click for you.
- **Money:** payments, contracts, pricing.

It still acts alone on what it can undo: drafts, branches, notes, opening and closing its own
agents. Secrets stay in your secrets manager; agents read them through your login, never into chat
or files.

## Start
**Requirements:** macOS (Apple silicon) or Linux, [Claude Code](https://claude.com/claude-code), the
[Herdr](https://herdr.dev) GUI (`/install` installs it), git, and python3 3.9 or newer. That's all
it's built on: Claude Code and Herdr on your machine, and markdown files on disk. No server.
Optional: a secrets manager CLI (Infisical, 1Password, Doppler or Bitwarden).

Keep two separate folders. The framework lives in `~/chief-of-staff`. Your mission, people,
projects and records live in **`~/manager`**, a private folder you can back up separately.
No fork is needed. For a new installation, choose a new or empty home.

```bash
git clone --branch vision https://github.com/szeka94/chief-of-staff ~/chief-of-staff
python3 ~/chief-of-staff/core/bin/cos.py install --home ~/manager
```

Finish the interview, exit that session and run `~/manager/bin/manager`. From then on
`manager` opens the window. See the [guide](docs/GUIDE.md) for private Git history and updates.

**Already running a manager inside a clone?** After updating, the launcher loads
[`migrate-install`](.claude/skills/migrate-install/SKILL.md) before normal startup.
It explains how to preserve your existing path, import your records and roll back.
You can also open the guide directly. Detection leaves your files in place.

## Try the demo
To see it run on a made-up portfolio (Ann's Bakehouse) with scripted agents, without touching your
home directory or calling a model:

```bash
./bin/demo          # open the demo in its own Herdr window
./bin/demo tour     # play the tour beat by beat
./bin/demo rm       # stop the demo and remove every trace
```

Without Herdr, run `./bin/demo --headless`. See [docs/DEMO.md](docs/DEMO.md).
