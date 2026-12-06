---
name: attention-answer
description: What to do when the owner's answer to an Attention item reaches you - a hub message of kind answer or dropped, from owner, saying who raised the item. Relay it to the agent that raised it while it runs, resume it or brief a worker when it has ended, or act on it yourself when you raised it; journal it. Use for the manager and for initiative managers, whenever such a message arrives (pushed in, typed in, or delivered when your session started), and when an attention_pending line comes in.
---

# An answer from Attention

Every answer to an Attention item comes to a manager, never straight to the agent that raised it:
to the item's initiative manager, or to the manager for an item of no initiative (or of an
initiative without an initiative manager). The owner's answers from the panel, the ones an agent
recorded from chat, and the decision dispatcher's all come this way. When you weren't running, the
hub kept it and delivered it when your session started.

It arrives as a hub message from `owner` (`<channel source="cos" sender="owner" kind="answer">`, or
typed in, starting `[cos hub] answer from owner`; kind `dropped` when the owner dropped the item).
Its body has:

- who answered (the owner, or what the dispatcher names) and the answer itself (`Choice:`, each
  question's answer, `Note:`);
- `Raised by:` the agent that raised it: its id and what it is, whether it is running now, and its
  session id, or `you.`, or no agent (an outbox decision, an item raised without the hub);
- `The item:` its id, its key, and its file in `attention/closed/`, which has the whole item.

Paths below are the manager's (`core/…`); an initiative manager reads `$MANAGER_HOME/core/…`.

## What to do

1. **Load this skill** if it isn't loaded, then read the item's file when the message isn't enough.
2. **Which case is it?**
   - **You raised it** (`Raised by: you.`, or your own outbox decision): it is your answer. Act on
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
       then `send` it the answer as above.
     - Otherwise: brief a new worker (the `open-agent` skill: a brief in `briefs/` that quotes the
       answer and names the item's file), or do it yourself when it is small.
     - The answer is a drop, or it ends the work: nothing to start. Close what was waiting on it.
   - **No agent raised it** (made from a file, raised without the hub): treat it as yours: act on
     it, or brief a worker.
3. **Journal it, in one line:** `HH:MM [<initiative>] attention: <title>: <answer, short> → relayed
   to <id> / resumed <id> / briefed <topic> / done`.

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
- **An `attention_pending` line** (manager only): an answer has waited too long for an initiative
  manager that doesn't start. Do what its action says: start that initiative manager, so its hub
  delivers it; if it can't start, follow this skill yourself for that answer, then delete the
  pending file the line names, so it isn't delivered again later.

## Your own rules

If `overrides/attention-answer.md` exists in the home (`$MANAGER_HOME/overrides/…` for an
initiative manager), read it now: it holds this home's additions, and where the two differ, it wins.
