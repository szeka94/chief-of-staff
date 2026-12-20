# Starting the manager, and the manager chip

The manager can be gone: its session ended, its tab was closed, a restart failed half way. Until
now, the only way back was the launcher (`manager`) in a terminal, and an agent that ran it from its
own shell could start the wrong thing. This is the one way to start it again, and the button in the
window that uses it.

## Status

Built in the manager-start PR, on Herdr app 0.1.21 (tried in a scratch window: the four faces of
the chip; the click is covered by the harness). Start is always fresh: the owner chose it over
resuming the last conversation, so no pointer to the last session is kept.

## One start path: `cos start --manager`

`core/lib/manager_start.py`, called by:

- `cos start --manager`, the command;
- `cos restart --manager` when the manager's tab is gone in an installation using legacy restart;
- the launcher (`bin/manager`) when no manager runs;
- the manager chip's Start manager.

It is **always a fresh session** with its first message ("Load the session-start skill and follow
it."), never a resumed conversation: the owner's choice. The session-start skill picks up from the
records, so a fresh session loses nothing that was written down, and a conversation that ended badly
isn't brought back.

What it does:

1. Nothing when the manager runs (a live Claude Code in tab `manager` of space `👑 manager`), or a
   start or restart of it is under way (below). It says which.
2. Otherwise it starts a copy of itself in a session of its own (`--detached`, a clean environment,
   `MANAGER_HOME` the manager's home) and returns at once, so a mod, a launcher or an agent's shell
   that asked may go away.
3. The copy opens the tab the way `cos restart` does (`start_tab`): the space again if it is gone,
   a tab whose Claude Code ended (a shell left) closed first, the channel warning passed, the tab
   kept first, the views built. It ends a signal watch an old session left holding the home's lock.

Its files, beside `cos restart`'s logs in the hub's folder (`$XDG_RUNTIME_DIR/cos-hub/restart/`):

| File | While | Says |
|---|---|---|
| `manager.pid` | a start, or a restart of the manager, runs | its pid: a second click, or a second `manager`, starts nothing |
| `manager.json` | after a start | `{"ok": …, "why": …}`: how the last start ended |
| `manager.log` | always | every run's output, each after a `---` line |

`cos start --manager --status` reads them, and Herdr, and prints one line of JSON: `running` (and
its terminal), `starting` (and the log's last line), or `down` (and whether the last start failed,
and why).

## The manager chip

`core/herdr/manager-chip/`, a block at the right end of the top bar: `attention.py install-layout`
puts the tab bar and the chip in a row, in the bar's place, once; `attention.py install-mod` links
the mod. Both run on every `manager`. The same mod with props `{part: "sidebar"}` is the
**Manager** block at the top of the sidebar (`manager-block`, over the Initiatives:
[attention.md](attention.md), "The sidebar"), with the same faces drawn as a row of the sidebar,
and in a folded sidebar the crown and a dot (a click shows the manager, or starts it when it has
gone).

| The manager | The chip shows | A click |
|---|---|---|
| runs | `👑 manager` and its status (working, idle, needs you) | shows its tab |
| gone for less than 10 s | `👑 manager …` | nothing |
| gone longer | **Start manager** | `cos start --manager` |
| starting (a start or a restart) | `Starting the manager…`, the log's last line as its tip | nothing |
| its start failed, or none came up in 2 minutes | `Not started` (why, as its tip), Retry, Log | Retry starts again; Log opens the log |

- Whether the manager runs is Herdr's to say (`agents()`, `terminals()` and the hub's
  `cos.role` label): nothing is run for it. cos is asked (`--status`, every 2 s) only while no
  manager shows.
- The 10 s grace and the pid file together keep the few seconds of a `cos restart --manager` from
  ever offering a second manager.
- It never starts the manager by itself: the owner clicks. A setup that is broken would otherwise
  start, fail and start again.
- No manager mid-question is "down": a Claude Code waiting on a dialog in the manager's tab is
  listed by Herdr, so the chip shows "needs you" and a click shows the tab.

## Tests

- `core/tests/test_manager_start.py`: the start path with test_cos's stand-in for Herdr.
- `core/tests/test_manager_chip.py`: the mod under Node (`core/tests/manager_chip/harness.mjs`:
  a clock the scenarios move, the clicks), and its link.
- `core/tests/test_attention.py` (`InstallLayout`): the chip's block, added once.
- `core/tests/test_bin_manager.py`: the launcher hands the start to cos.
