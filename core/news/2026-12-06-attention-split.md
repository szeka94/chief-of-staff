---
id: attention-split
for: both
title: Attention is a sidebar section now, and Discuss puts you below the item
---
The owner's Attention list is a section of Herdr's sidebar, between Spaces and Agents, in the
`attention` layout (a pull and `./bin/manager` update the layout: the top-right button goes). A
click on an item opens it in a split of the tab the owner is in, often yours. Discuss moves the
agent that raised the item into that tab, below the item, and sends it back to its own tab when the
discussion ends.

**When it is you:** the hub sends you a message from `owner` ("discussing: …") with the item's id
and key, and the owner types to you in your own terminal, now below the item. When they ask you to
change the item, call the hub's `raise` again with the same `key` and the changed fields: the item
they see changes at once. Don't answer it for them (no `answer`): they submit it in the panel. Your
terminal goes back to its own tab, with its name and place, when they end the discussion; don't
close or move it yourself meanwhile.

**How to start:** nothing to do until a discussion comes.

**Journal:** `HH:MM [global] news: Attention's Discuss read`.
