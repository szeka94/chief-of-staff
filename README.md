# chief-of-staff

## TL;DR
One AI manager you talk to about everything you run, so your attention goes only where it's needed.

![Attention: items land in one list, Discuss brings the agent below the item, it updates the item, you answer, and the manager relays it](docs/attention-demo.gif)

*Attention, in 30 seconds. The agents in this demo are scripted.*

**Requirements:** macOS (Apple silicon) or Linux, [Claude Code](https://claude.com/claude-code),
the [Herdr](https://herdr.dev) GUI (`/install` installs it), git, and python3 3.9 or newer.
Optional: a secrets manager CLI (Infisical, 1Password, Doppler or Bitwarden).

## What it is
A chief of staff that runs on AI agents in the Herdr GUI. It knows your goals and priorities, works
across everything you run, and brings you only what needs you. You talk to one manager: it keeps
the picture, starts the work, follows it, and tells you where things stand in one message.

## What it understands
Plain files it keeps up to date:
- **The business:** your goals, your priorities, and what to say no to.
- **People:** who owns what, how each person works best, open threads, what they promised and by
  when. Your own notes, written from what you tell it and from your meetings.
- **Commitments:** every promise made in a meeting, an email or a chat, by you or to you, tracked
  until it's done.
- **Rhythm:** a daily briefing, weekly priorities, meeting prep, a short brief before each 1:1.

## Initiatives
Everything you run is an initiative: a codebase with its own skills and agents, a marketing push
with research and drafting agents, a client account with its notes and next steps. Say what you
want started; the manager sets up its space, opens the right agent and follows the work.

## It shapes itself
You don't configure it. Tell it how you want things done ("brief me at 8", "never email clients
without me", "track hiring as its own initiative"), and it works out where that belongs: its
mission, an initiative's notes, a skill, or a signal. Then it changes itself and tells you what
changed.

## Initiative managers
An initiative that needs a whole day of attention gets its own initiative manager: a second
instance scoped to that one initiative, running in the initiative's own folder, owning its feature
work end to end and reporting up to the manager through the hub, the one channel every agent
talks through (each report is also kept as a file, in git). The manager asks you which
initiatives get one. Starting the initiative starts it as the first tab.
You still hear one voice for the whole portfolio.

## Herdr GUI
The manager has its own space. Every initiative is a space beside it, with a tab per agent. You see
the work happening in parallel, and you can step into any tab.

## What makes it work
1. **It acts on signals** (calendar, email, boards, CI, whatever you plug in) instead of waiting to
   be asked. Silence is the default; it interrupts only for what matters.
2. **Memory you own:** markdown files in git, on your machine. Readable, auditable, portable.
3. **A clear trust model:** what it may do alone, hard limits, and nothing goes out (email,
   messages, payments) until you say so. Secrets stay in your secrets manager; agents read them
   on your login, never into chat or files.
4. **It closes loops:** it hands real work to agents and follows it to the end.

## Start
Your copy will hold your notes, people and plans, so keep it in a **private** repo of your own. Don't
use GitHub's Fork button: a fork of a public repo is public. Clone this one and push it to a new
private repo, keeping this one as `upstream` so you can pull improvements:

```bash
git clone https://github.com/szeka94/chief-of-staff ~/chief-of-staff && cd ~/chief-of-staff
git remote rename origin upstream          # updates come from here
git remote add origin <your-private-repo> && git push -u origin main
./bin/manager
```

It asks three questions and sets itself up. Everything else: [docs/GUIDE.md](docs/GUIDE.md).
