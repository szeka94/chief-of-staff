# Design: the decision dispatcher, and agents that can see Attention

A design record: why every Attention item now passes a decision dispatcher before it reaches the
owner, what a dispatcher is, how one is chosen and added, and where this is going. Attention itself
is [attention.md](attention.md); the guide is section 15.

## Status

The hub's `attention` tool and the default `passthrough` dispatcher are built. The decision
model is not built. A live demo of the Attention flow still waits for the owner on a display.

## Why

Attention gathers everything that needs the owner in one list. That is the first step. The next is
for the owner to be needed less: many items are the same question again (a merge of a green
ticket, a review of a plan that follows the house rules), and the owner's earlier answers already
say what they would answer. Over time the owner should step out of the loop for those, and stay in
it for the rest.

Two things were missing for that:

1. **Agents couldn't see the list.** They could put items in and record answers, but not read what
   was there or what had been decided. Something that learns from the owner's answers has to be
   able to read them.
2. **There was no place to decide before the owner.** Every item went straight to the list.

This change adds both, and changes nothing the owner sees: the only dispatcher shipped passes
every item through to them.

## Agents can see the list: the hub's `attention`

A hub tool beside `raise` and `answer`. Its scope is enforced by the hub from who is calling, never
by an argument, and it is the same rule `answer` uses (`attention.may_see`, one function for both):

| who | sees |
|---|---|
| the manager | every item, every initiative |
| an initiative manager | its own initiative's items only, by design |
| any other agent | the items it raised |

`state`: `open` (the default), `answered` (answered or dropped: the history), or `all`.
`initiative` filters within what the role sees (an initiative manager asking for another
initiative is refused). `limit`: 20 by default, at most 100. Each item gives its id, kind,
initiative, state, who raised it, how long ago, its title, and for an answered or dropped one the
choice, the answers, the note and who decided. `id` gives one item in full, header and body.

The history is `attention/closed/`: every answered or dropped item, kept, never deleted. Each one
records the answer (`answer`), who decided (`decided_by`: `owner`, or what a dispatcher names) and
how it came (`answered_via`: the panel, the agent that recorded a chat answer, or
`dispatcher <name>`). That is what a decision model will learn from.

## The dispatcher

Every item raised or updated passes it, wherever it comes from: the hub's `raise`, the CLI's
`raise`, and the decisions the `attention_decisions` source makes from initiative managers'
outboxes. `core/lib/dispatch.py`:

```python
class Dispatcher:
    name: str = ""

    def route(self, item: dict, body: str, history: History) -> Routing:
        ...
```

- `item` is the open item's fields (its front matter, plus `id` and `path`), `body` its Markdown.
- `history` reads `closed/`: `history.items()` (newest answer first, each with its fields) and
  `history.body(item)`.
- It returns a `Routing`:
  - `Routing("owner")`: leave it in the owner's list. Today's behaviour.
  - `Routing("decided", answer={"choice", "answers", "note"}, decided_by="manager")`: decide it.
    The answer gets exactly the owner's checks (`attention.check_answer`); the item is answered
    through `attention.respond()`, the one path every answer takes, so it goes to the raiser (or its
    initiative manager, or that one's inbox) exactly as the owner's answer would, is filed in
    `closed/` with `decided_by`, and never appears in the owner's list. The message says who
    decided. `decided_by` can't be `owner`: only the owner answers as the owner.
  - Later perhaps `ask`: a question back to the raiser before anything reaches the owner. Not
    built: nothing uses it yet.
- It writes nothing itself: what it returns is carried out for it, by one function
  (`dispatch.run`), so the history stays the one record.

The only dispatcher shipped is **`passthrough`**: every item to the owner.

### Choosing one

`manager.toml`, in the manager's home:

```toml
[attention]
dispatcher = "passthrough"        # the default when unset
```

The name is checked (a-z, 0-9 and `_`, starting with a letter). `passthrough` is built in; any
other name is a file in the home, `dispatchers/<name>.py`, the way a fork adds a signal source. It
must define one subclass of `Dispatcher`:

```python
# dispatchers/merges.py
from dispatch import DECIDED, Dispatcher, Routing


class Merges(Dispatcher):
    def route(self, item, body, history):
        if item["kind"] == "merge" and item.get("initiative") == "blog":
            return Routing(DECIDED, {"choice": "Merge"}, decided_by="manager")
        return Routing()
```

`dispatchers/` is the fork's own (bin/manager's `FORK_LOCAL`): upstream never ships one.

### When it goes wrong

A dispatcher never loses an item, and never fails quietly. An unknown name, a bad name, a file that
doesn't load, a `route` that raises, or a routing that isn't valid (an unknown route, no
`decided_by`, an answer the owner couldn't have given): the item goes to the owner, and

- the raiser is told, in what `raise` returns (the CLI's `raise` puts it in its JSON);
- the manager gets an IMPORTANT `attention_dispatcher` signal line saying what is wrong and that
  every item goes to the owner until it is fixed. It is said once until the problem changes
  (`attention/.dispatcher-problem` keeps the last one), and said again if it comes back after the
  dispatcher worked.

## What the owner sees

Nothing new while the dispatcher is `passthrough`. The Herdr panel lists open items, so an item a
dispatcher decided never appears there; who decided it is in its `closed/` file, and in the hub's
`attention` (`state: answered`).

## Later: a decision model

What `passthrough` stands in for. Not built; recorded here so the pieces above are shaped for it.

- **It learns from the owner's answered items.** `closed/` holds, for every item, what was asked
  (kind, initiative, title, about, decide, options, the body) and what the owner answered. A model
  reads that history and proposes how it would decide items like them.
- **The owner approves its policy, line by line.** The model doesn't act on what it inferred. It
  proposes rules ("merge a ticket PR into its feature branch when CI is green and the review found
  nothing"), and only the lines the owner approves are its policy. The policy is a file in the
  home the owner can read and edit, and every decision names the line it used.
- **The owner's limits stay theirs.** Production, merges to main, money, and anything sent outside
  (to a client, a partner, the public) are never decided by the model unless the owner delegates
  that, explicitly, in the policy. Everything else unclear goes to the owner, as today.
- **Every decision is in the history**, with `decided_by` and the policy line, so the owner can
  read what was decided for them, and correct it; a correction is an answer the model learns from.

The planned architecture is, in the owner's words, "some kind of JEV based decision model
architecture". It is to be designed; this document doesn't define it.

## Decisions

- **One place, after the item is written.** The dispatcher runs on the open item, after `raise`
  wrote it, so an item is never lost between raising and routing, and a decided item's `closed/`
  file has everything the open one had. For the moment between the two, the panel could show it.
- **A decided answer takes the owner's path.** `respond()` is the one way an answer comes back,
  for the panel, for chat, and now for a dispatcher: the same checks, the same delivery, the same
  record. The dispatcher can't skip the checks or write the history itself.
- **The scope is the hub's.** What an agent may see is decided from who it is (the hub knows), with
  the rule `answer` already used, now one function for both.
- **Fail to the owner, loudly.** Falling back to `passthrough` is always safe (it is today's
  behaviour), so a broken dispatcher costs the owner some items, never an item; the signal line
  makes sure it is fixed rather than silently ignored.
