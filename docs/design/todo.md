# The TODO pane

A Herdr mod (`core/herdr/todo`) that shows the home's `TODO.md`, the one list the owner and the
agents share (`core/templates/TODO.md`). It reads the same file the manager and Obsidian do; it keeps
no copy of its own.

## What it shows

- **Now** first: the items under a `## Now` heading, in the file's order. This is the manager's
  ordered focus for the day, which it rewrites as things change. The first open line is **Next**.
  A missing `## Now`, or one with no item, shows nothing at all (no placeholder).
- **Which items.** Props `{initiative}`: in an initiative's space, the lines tagged with its name
  (`#shop`). Without it (the manager's space), every line, tags shown. A tag is a `#word` with a
  letter in it, as Obsidian has it: `#309` is a ticket number, not a tag.
- **The list**, below Now: every open item outside Now and Done today, read-only (sub-items stay
  with their item). In an initiative's space, the ones tagged with it, wherever they are filed. In
  the manager's space, all of them grouped by initiative: by an item's first tag, else by the
  heading it is under, groups in the order they first appear. A click on a group's name opens or
  folds it; groups start folded and the pane remembers which the owner opened. An item from the
  Agents section says so.
- **Live.** It reads the file again when its folder changes (`watchFolder`), and every 15 s in case
  a watch can't be had.

The home is `props.home`, else the one `cos-home` in Herdr's folder names (`chat.py install-mod`
writes it and links the mod as `mods/todo`).

## The one write: ticking a Now line

A click on a Now line's box ticks it in `TODO.md`. Only a click does: the pane has no command that
ticks, so no agent can tick through it. The write is as small and as careful as it can be:

1. The file is read again just before the write.
2. The line must still be at the place it was shown and read exactly as it did, an open item. If it
   moved or changed, nothing is written: the pane says so and shows the file as it is now.
3. Only that line's `[ ]` becomes `[x]`: every other byte, line endings included, stays.
4. The write replaces the file atomically and only if it still reads as it did at step 1
   (`writeTextFile`'s expected text). Someone else's write in between refuses it the same way.

## The other write: moving a Now line

Each Now line has an up and a down arrow. A click swaps the line with the Now line shown next to it
(in an initiative's space, its own neighbour: the lines it doesn't show stay where they are). The
two lines trade places in `TODO.md` and nothing else changes, under the same rules as a tick: read
again first, refused if either line moved or changed, written only if nobody wrote in between. Next
follows the new first open line. Arrows rather than dragging: Herdr's kit has no list drag, and a
click is one exact change.

`archive.py` runs on every change to `TODO.md` and moves a ticked line to `## Done today`, so a
ticked Now line leaves the block seconds later and Next moves on to the following open line.
Unticking isn't offered.

## Where it goes

Placing the pane is the install's layout: a pane split under whatever sits beside the chat
(`pane.split {direction: "down", mod: "todo", props: {initiative}}`). The framework ships the mod
and links it; it opens no pane by itself.

## Status

Built: the Now block and the list, tested under Node stand-ins for Herdr
(`core/tests/test_todo_mod.py`). Ticking a list item isn't offered yet.
