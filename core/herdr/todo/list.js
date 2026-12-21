// Reading the home's TODO.md (core/templates/TODO.md) for the TODO pane, and the one write it makes:
// a tick on a line of `## Now`. Pure functions on the file's text, so they run under Node as they do
// in Herdr (core/tests/test_todo_mod.py).
//
// An item is a line `- [ ] text` or `- [x] text`. Its tags are the `#name` words in it that have a
// letter (Obsidian's rule: `#309` is a ticket number, not a tag). An initiative's items are the ones
// tagged with its name.

const ITEM = /^(\s*)- \[([ xX])\] (.*)$/;
const TAG = /(^|\s)#([\w/-]*[A-Za-z_][\w/-]*)/g;

// The lines of `text`, each without its "\n" (a "\r" stays, so a line compares as it was read).
export function lines(text) {
  return (text ?? "").split("\n");
}

// The `#tags` in an item's text, lower-cased, in order.
export function tags(text) {
  return [...text.matchAll(TAG)].map((m) => m[2].toLowerCase());
}

// The item text without its tags.
export function untagged(text) {
  return text.replace(TAG, "$1").replace(/\s{2,}/g, " ").trim();
}

// The items under the heading `## <name>` (to the next `## ` or `# ` heading), in file order:
// [{line, raw, done, text, tags}]: `line` counts from 0, `raw` is the whole line as read. [] when
// the file has no such heading.
export function section(text, name) {
  const all = lines(text);
  const head = `## ${name}`.toLowerCase();
  const start = all.findIndex((l) => l.trimEnd().toLowerCase() === head);
  if (start < 0) return [];
  const out = [];
  for (let i = start + 1; i < all.length; i++) {
    if (/^#{1,2} /.test(all[i])) break;
    const m = ITEM.exec(all[i].replace(/\r$/, ""));
    if (m && !m[1]) out.push({ line: i, raw: all[i], done: m[2] !== " ", text: m[3], tags: tags(m[3]) });
  }
  return out;
}

// The Now block: `## Now`'s items, in the file's order (the manager's order for the day).
export function now(text) {
  return section(text, "Now");
}

// The items an initiative's space shows: those tagged with its name (all of them without one).
export function mine(items, initiative) {
  if (!initiative) return items;
  const want = initiative.toLowerCase();
  return items.filter((it) => it.tags.includes(want));
}

// The index in `items` of the first open one (the Next step), or -1.
export function next(items) {
  return items.findIndex((it) => !it.done);
}

// `text` with `item` ticked, or why it can't be: {text} or {refused}. Only that line's "[ ]" becomes
// "[x]"; every other byte stays. It refuses when the line is no longer where it was shown or no
// longer reads as it did (the file changed since: show it again), or is ticked already.
export function tick(text, item) {
  const all = lines(text);
  if (all[item.line] !== item.raw) return { refused: "the line moved or changed since it was shown" };
  const m = ITEM.exec(item.raw.replace(/\r$/, ""));
  if (!m || m[1] || m[2] !== " ") return { refused: "the line is not an open item" };
  let at = 0;
  for (let i = 0; i < item.line; i++) at += all[i].length + 1;
  at += item.raw.indexOf("- [ ] ") + 3;
  return { text: text.slice(0, at) + "x" + text.slice(at + 1) };
}

// `text` with the lines of items `a` and `b` (two Now lines) swapped, or why not: {text} or
// {refused}. Each moves whole, line ending and all; every other line stays where it was. Refused
// when either line is no longer where it was shown or no longer reads as it did.
export function swap(text, a, b) {
  const all = lines(text);
  if (a.line === b.line || all[a.line] !== a.raw || all[b.line] !== b.raw) {
    return { refused: "the lines moved or changed since they were shown" };
  }
  all[a.line] = b.raw;
  all[b.line] = a.raw;
  return { text: all.join("\n") };
}

// Every open item outside Now and Done today, in file order: [{line, raw, done, text, tags, under}],
// `under` the heading it sits under (the nearest `###`, else `##`), and `agents` when that `##` is
// Agents. Sub-items (indented) belong to their item and aren't listed.
export function open(text) {
  const out = [];
  let top = "", sub = "";
  lines(text).forEach((raw, i) => {
    const l = raw.replace(/\r$/, "");
    if (/^## /.test(l)) { top = l.slice(3).trim(); sub = ""; return; }
    if (/^### /.test(l)) { sub = l.slice(4).trim(); return; }
    if (/^# /.test(l)) { top = sub = ""; return; }
    const skip = ["now", "done today"].includes(top.toLowerCase());
    const m = ITEM.exec(l);
    if (skip || !m || m[1] || m[2] !== " ") return;
    out.push({ line: i, raw, done: false, text: m[3], tags: tags(m[3]), under: sub || top,
      agents: top.toLowerCase() === "agents" });
  });
  return out;
}

// The manager's groups: one an initiative, by an item's first tag (an item without one goes under
// its heading's name), in the order each first appears: [{name, items}].
export function groups(items) {
  const by = new Map();
  for (const it of items) {
    const name = it.tags[0] || it.under || "other";
    if (!by.has(name)) by.set(name, []);
    by.get(name).push(it);
  }
  return [...by].map(([name, items]) => ({ name, items }));
}
