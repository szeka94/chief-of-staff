---
name: attention-answer
description: What to do when the owner's answer to an Attention item reaches you - a hub message of kind answer or dropped, from owner, saying who raised the item. Relay it to the agent that raised it while it runs, resume it or brief a worker when it has ended, or act on it yourself when you raised it; when it is for an initiative manager that isn't running (the manager), do it when it is yours, or start that initiative manager with it; journal it. Use for the manager and for initiative managers, whenever such a message arrives (pushed in, typed in, or delivered when your session started), and when an attention_pending line comes in.
---

# An answer from Attention

Every answer to an Attention item comes to a manager, never straight to the agent that raised it:
to the item's initiative manager, or to the manager for an item of no initiative (or of an
initiative without an initiative manager). The owner's answers from the panel, the ones an agent
recorded from chat, and the decision dispatcher's all come this way. When the initiative manager
isn't running and the manager is, it comes to the manager at once, saying whose it is. When you
weren't running, the hub kept it and delivered it when your session started (a manager starting
before an initiative manager that isn't running gets that one's answers too).

It arrives as a hub message from `owner` (`<channel source="cos" sender="owner" kind="answer">`, or
typed in, starting `[cos hub] answer from owner`; kind `dropped` when the owner dropped the item).
Its body has:

- who answered (the owner, what the dispatcher names, or `Not the owner: a shell …` for one given
  from a shell without the panel's click) and the answer itself (`Choice:`, each question's
  answer, `Note:`);
- `Raised by:` the agent that raised it: its id and what it is, whether it is running now, and its
  session id, or `you.`, or no agent (a decision message or outbox entry, an item raised without the hub);
- `The item:` its id, its key, and its file in `attention/closed/`, which has the whole item.

Paths below are the manager's (`core/…`); an initiative manager reads `$MANAGER_HOME/core/…`.

## What to do

1. **Load this skill** if it isn't loaded, then read the item's file when the message isn't enough.
2. **Is it for an initiative manager that isn't running?** (Manager only. The message says "This
   answer is for <i>'s initiative manager, which isn't running, so it came to you", and its todo
   line says which case it looks like.) Then you decide who does the work:
   - **It is yours to do**: the raiser runs (relay it, as below), or the work is small and yours
     (file a ticket on that initiative's board, tell an agent, a note, a small action). Do what the
     answer says, within what the item asked.
   - **It needs that initiative manager**: a merge, a permission or decision it asked for, an item
     it raised itself, work on its branch, its board or its agents' context. Start it with the
     task: `cos run <i> manager`, or the hub's `start` <i> with words ["manager"]. Once it shows in
     `list_agents`, `send` it the answer, kind `answer` (`dropped` for a drop), word for word, with
     the item's file and one line on what to do:

     ```
     The owner's answer to “<title>” (<id>), which came to me while you weren't running: <the
     answer, as given>. The item: <its closed file>. Please carry it out.
     ```
   - **A drop**: nothing to start. Close what waited on it; the initiative manager sees it in its
     Attention history.
   - Journal which you did (step 4). The same answer is never delivered to both of you: you have
     it, so it isn't kept for the initiative manager.
3. **Which case is it?**
   - **You raised it** (`Raised by: you.`, or your own decision message or outbox entry): it is your answer. Act on
     it, within what the item asked.
   - **The raiser runs** (`running now`): relay it with the hub's `send`, to its id, kind `answer`
     (`dropped` for a drop), the item's title as the title. Say it is the owner's answer, relayed,
     then the answer word for word, and the item's file:

     ```
     The owner's answer to your Attention item “<title>” (<id>), relayed: <the answer, as given>.
     The item: <its closed file>
     ```

     Add a line of your own only when the agent needs it (what to do next, a limit that applies).
   - **It recorded the answer itself** (the message says it has it): nothing to relay. Take it into
     your records.
   - **The raiser has ended**: decide who does the work.
     - The work needs that agent's context (a half-done branch, a long investigation), and its
       session is known: resume it, `python3 core/bin/attention.py resume <item id>`, which opens
       its conversation in a new tab of its initiative's space, with the hub, and prints its id;
       then `send` it the answer as above. It refuses a launcher that can't resume (`resume =
       false`) and an initiative manager that runs in a newer session: start it with `cos run <i>
       manager` (or send to the one that runs), or brief a worker.
     - Otherwise: brief a new worker (the `open-agent` skill: a brief in `briefs/` that quotes the
       answer and names the item's file), or do it yourself when it is small.
     - The answer is a drop, or it ends the work: nothing to start. Close what was waiting on it.
   - **No agent raised it** (made from a decision message or file, raised without the hub): treat it as yours: act on
     it, or brief a worker.
4. **Journal it, in one line:** `HH:MM [<initiative>] attention: <title>: <answer, short> → relayed
   to <id> / resumed <id> / briefed <topic> / started <i>'s manager with it / done`.

## Limits

- **Never change the answer.** Relay it as given; when it looks wrong or out of date, relay it and
  say what you see, or ask the owner (a new item), but don't decide for them.
- **An answer is the owner's approval only for what the item asked.** Merging, deploying, money and
  anything sent outside still need what they always need, unless the item asked exactly that.
- **One answer, once.** If the same answer reaches you twice, relay it once.
- **What waits on the owner is an Attention item, always.** Never leave a "waiting on you" or
  "reply X" in chat alone: the owner's list must show everything that waits on them. When an answered
  item can't be carried out (the harness refused it, it went stale, a check failed), raise it again at
  once with the same key plus `-blocked`. Say what was refused and the exact error. Say what will
  unblock it and where to do it (for example: "type `merge 12` in the shop manager tab, or click
  Discuss and type it there"). Then keep doing the rest of your work. One refusal is one fact: say
  what it was, and don't turn it into a rule ("panel answers never work") without a second case.
- **A permission prompt is answered by the owner's click, not relayed.** An item whose key starts
  with `permission-` is one of Claude Code's permission prompts, raised by the hub: the owner's
  Allow or Deny goes to that agent's Claude Code as the prompt's answer, and no answer message
  comes to you. Nobody else answers it: `answer` refuses it.
- **Not the owner's.** An answer that says `Not the owner: a shell …` (or a name) was given from a
  shell without the panel's click: an agent's or a script's. Carry it out only as far as that
  decider may decide; anything that needs the owner's approval (a merge, money, sending outside)
  still needs it: raise an item for it.
- **An `attention_pending` line** (manager only): an answer has waited too long and your hub
  didn't take it. Do what its action says: when it is for an initiative manager, act on it as in
  step 2 (yours, or start that initiative manager with it); then delete the pending file the line
  names, so it isn't delivered again later.

## Your own rules

If `overrides/attention-answer.md` exists in the home (`$MANAGER_HOME/overrides/…` for an
initiative manager), read it now: it holds this home's additions, and where the two differ, it wins.
