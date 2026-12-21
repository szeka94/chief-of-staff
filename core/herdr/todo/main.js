// The TODO pane: the home's TODO.md (core/templates/TODO.md), read-only but for one thing, the Now
// block. Props {initiative?, home?}: in an initiative's space, its name, and the pane shows that
// initiative's items; without one (the manager's space) it shows them all, grouped by initiative
// (list.js groups), each group folded or opened by a click on its name and remembered (localStorage,
// OPENED). Groups start folded. The home is props.home, else the one `cos-home` in Herdr's folder
// names (chat.py install-mod writes it).
//
// Now is the manager's ordered focus list for today, the items under `## Now`, which the manager
// rewrites as things change. It is shown first, in its order; in an initiative's space only the lines
// tagged with it. The first open line is Next. A click on a line's box ticks it in TODO.md: that line's
// "[ ]" becomes "[x]" and nothing else changes. The file is read again just before the write, and the
// write is refused (and the file shown again) when the line moved or changed since it was shown, or
// the file changed between that read and the write (writeTextFile's expected text). Only a click here
// ticks: the pane has no command that does. A missing or empty `## Now` shows nothing.
// A line's up and down arrows swap it with the Now line shown above or below it (in an initiative's
// space, its own neighbour): the two lines trade places in TODO.md, by the same careful write, and
// Next follows the new first open line.
//
// Below Now, the open items outside Now and Done today, read-only: in an initiative's space its own,
// in the manager's space every one, by group. An item from the Agents section says so.
//
// Live: the file is read again when the home's folder says it changed (watchFolder), and
// every POLL_MS in case a watch can't be had.
import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, TextView } from "gpui-base";
import { props, theme, appHome, readTextFile, writeTextFile, watchFolder, checking } from "herdr";
import { now, open, groups, mine, next, tick, swap, untagged } from "./list.js";

export const POLL_MS = 15000;     // read again this often, whatever the watch says
export const NOTE_MS = 6000;      // a refused tick says so this long
export const OPENED = "todo.open";  // localStorage: the groups the owner opened, {name: true}
const FILE = "TODO.md";

export default class Todo extends View {
  init(_props, cx) {
    const p = props() || {};
    this.initiative = typeof p.initiative === "string" && p.initiative ? p.initiative : null;
    this.home = typeof p.home === "string" && p.home ? p.home : null;
    this.text = null;             // TODO.md as last read; null: not read yet or not there
    this.error = null;
    this.note = null;             // why the last tick was refused
    this.busy = false;
    this.opened = remembered();
    if (checking()) return;
    cx.spawn(async (cx) => {
      await this.load();
      cx.notify();
      for (;;) {                  // ends when the copy closes (its pending watch is cancelled)
        if (!this.home) return;
        try {
          const changed = await watchFolder(this.home);
          if (!changed.length) return;  // cancelled: the poll alone keeps it live
          if (changed.some((f) => f === this.home || f === this.path())) {
            await this.load();
            cx.notify();
          }
        } catch {
          return;                 // no watch here: the poll alone keeps it live
        }
      }
    });
    cx.timer.every(POLL_MS, (cx) => { this.load().then(() => cx.notify()); });
  }

  path() { return `${this.home}/${FILE}`; }

  async load() {
    try {
      if (!this.home) this.home = ((await readTextFile(`${appHome()}/cos-home`)) || "").trim() || null;
      if (!this.home) { this.error = "No manager's home: Herdr's cos-home names none."; return; }
      this.text = await readTextFile(this.path());
      this.error = this.text === null ? `No ${FILE} in ${this.home}.` : null;
    } catch (e) {
      this.error = String(e?.message ?? e);
    }
  }

  // The Now lines this pane shows.
  shown() { return mine(now(this.text), this.initiative); }

  // A click on a line's box: tick it in the file as it is now, or say why not and show the file again.
  // A click on a line's box: tick it in the file as it is now, or say why not and show the file again.
  tickLine(item, cx) {
    this.change("ticked", (fresh) => tick(fresh, item), cx);
  }

  // A click on a line's up or down arrow: swap it with the Now line shown next to it.
  move(items, i, by, cx) {
    const other = items[i + by];
    if (other) this.change("moved", (fresh) => swap(fresh, items[i], other), cx);
  }

  // Write one change to TODO.md: `edit` gets the file as it is now and gives {text} or {refused}.
  // Written only if the file still reads so when the write lands (writeTextFile's expected text).
  change(what, edit, cx) {
    if (this.busy) return;
    this.busy = true;
    cx.spawn(async (cx) => {
      try {
        const fresh = await readTextFile(this.path());
        const r = fresh === null ? { refused: `${FILE} is gone` } : edit(fresh);
        if (r.refused) {
          this.say(`Not ${what}: ${r.refused}. Shown again as it is now.`, cx);
          this.text = fresh;
        } else {
          await writeTextFile(this.path(), r.text, fresh);
          this.text = r.text;
          this.note = null;
        }
      } catch {
        this.say(`Not ${what}: ${FILE} changed while it was being written. Shown again as it is now.`, cx);
        await this.load();
      } finally {
        this.busy = false;
        cx.notify();
      }
    });
    cx.notify();
  }

  say(note, cx) {
    this.note = note;
    cx.timer.after(NOTE_MS, (cx) => { if (this.note === note) { this.note = null; cx.notify(); } });
  }

  render(_cx) {
    const t = theme();
    const root = v_flex().id("todo").size_full().bg(t.background).text_size(12.5).text_color(t.foreground);
    if (this.error) return root.child(div().p(14).text_color(t.dim).child(this.error));
    const items = this.shown();
    const rest = mine(open(this.text), this.initiative);
    const at = next(items);
    const body = v_flex().id("todo-body").flex_1().min_h(0).overflow_y_scrollbar().pb(10);
    if (items.length || this.note) {
      body.child(this.head(t, "todo-now-head", "Now", at < 0 ? "all done" : `${items.filter((it) => !it.done).length} left`))
        .when(Boolean(this.note), (el) => el.child(div().id("todo-note").flex_none().mx(10).mb(6).px(8).py(5).rounded(5)
          .bg(t.blocked + "1f").text_size(11.5).text_color(t.blocked).child(this.note)))
        .child(v_flex().id("todo-now").px(8).gap(2).children(items.map((it, i) => this.row(t, items, i, i === at))));
    }
    if (rest.length) {
      body.child(this.head(t, "todo-list-head", this.initiative ? "Open" : "All open", String(rest.length)));
      if (this.initiative) body.child(v_flex().id("todo-list").px(8).gap(1).children(rest.map((it) => this.item(t, it))));
      else body.child(v_flex().id("todo-groups").px(8).gap(1).children(groups(rest).map((g) => this.group(t, g))));
    }
    return root.child(body);
  }

  head(t, id, title, count) {
    return h_flex().id(id).flex_none().h(32).px(14).gap(8).items_center()
      .child(div().font_semibold().child(title))
      .child(div().text_color(t.dim).child(count));
  }

  // A group of the manager's list: its name, a click folds or opens it, and its items when open.
  group(t, g) {
    const on = Boolean(this.opened[g.name]);
    return v_flex().id(`todo-group-${g.name}`).w_full()
      .child(h_flex().id(`todo-fold-${g.name}`).h(26).px(6).gap(6).items_center().rounded(5).cursor_pointer()
        .hover((s) => s.bg(t.hover)).tooltip(on ? "Fold it" : "Open it")
        .on_click((_e, cx) => { cx.stop_propagation(); this.fold(g.name); cx.notify(); })
        .child(svg(`mods/todo/icons/chevron-${on ? "down" : "right"}.svg`).size(12).flex_none().text_color(t.dim))
        .child(div().font_medium().child(g.name))
        .child(div().text_color(t.dim).child(String(g.items.length))))
      .when(on, (el) => el.child(v_flex().pl(14).gap(1).children(g.items.map((it) => this.item(t, it)))));
  }

  fold(name) {
    if (this.opened[name]) delete this.opened[name];
    else this.opened[name] = true;
    remember(this.opened);
  }

  // One open item of the list, read-only: a dim box, its text without tags, and whether it is an
  // agent's.
  item(t, it) {
    return h_flex().id(`todo-item-${it.line}`).w_full().items_start().gap(8).px(6).py(4)
      .child(div().flex_none().mt(2).size(13).rounded(3).border(1).border_color(t.border))
      .child(v_flex().flex_1().min_w(0)
        .child(TextView.markdown(`todo-item-text-${it.line}`, untagged(it.text)).raw_html(false).w_full().text_size(12)
          .text_color(t.muted)))
      .when(it.agents, (el) => el.child(div().flex_none().px(5).h(16).flex().items_center().rounded(4).bg(t.chrome)
        .text_size(10).text_color(t.dim).child("agents")));
  }

  // One Now line: its box, its text (tags dropped in an initiative's space, where they are all its
  // own), and Next on the first open one.
  row(t, items, i, isNext) {
    const it = items[i];
    const box = div().id(`todo-box-${it.line}`).flex_none().mt(2).size(15).rounded(4).border(1).flex().items_center()
      .justify_center()
      .border_color(it.done ? t.done : isNext ? t.accent : t.input)
      .bg(it.done ? t.done : t.background)
      .when(it.done, (el) => el.child(svg("mods/todo/icons/check.svg").size(11).text_color(t.background)))
      .when(!it.done && !this.busy, (el) => el.cursor_pointer().tooltip("Done: tick it in TODO.md")
        .hover((s) => s.bg(t.hover))
        .on_click((_e, cx) => { cx.stop_propagation(); this.tickLine(it, cx); }));
    const words = this.initiative ? untagged(it.text) : it.text;
    const text = TextView.markdown(`todo-text-${it.line}`, words).raw_html(false).w_full().text_size(12.5)
      .text_color(it.done ? t.dim : t.foreground);
    return h_flex().id(`todo-row-${it.line}`).w_full().items_start().gap(8).px(6).py(5).rounded(6)
      .when(isNext, (el) => el.bg(t.accent + "1a").border_l(2).border_color(t.accent))
      .child(box)
      .child(v_flex().flex_1().min_w(0).gap(2)
        .when(isNext, (el) => el.child(div().text_size(10.5).font_semibold().text_color(t.accent).child("NEXT")))
        .child(it.done ? div().line_through().child(text) : text))
      .child(v_flex().flex_none().gap(1)
        .child(this.arrow(t, it, "up", i > 0 ? () => (cx) => this.move(items, i, -1, cx) : null))
        .child(this.arrow(t, it, "down", i < items.length - 1 ? () => (cx) => this.move(items, i, 1, cx) : null)));
  }

  // A line's up or down arrow; dim and inert at the end of the list.
  arrow(t, it, way, act) {
    const live = Boolean(act) && !this.busy;
    return div().id(`todo-${way}-${it.line}`).p(1).rounded(3).text_color(live ? t.dim : t.border)
      .when(live, (el) => el.cursor_pointer().tooltip(way === "up" ? "Move up" : "Move down")
        .hover((s) => s.bg(t.hover).text_color(t.foreground))
        .on_click((_e, cx) => { cx.stop_propagation(); act()(cx); }))
      .child(svg(`mods/todo/icons/arrow-${way}.svg`).size(11));
  }
}

function remembered() {
  try {
    const v = JSON.parse(localStorage.getItem(OPENED));
    return v && typeof v === "object" ? v : {};
  } catch { return {}; }
}

function remember(opened) {
  try { localStorage.setItem(OPENED, JSON.stringify(opened)); } catch { /* fine: not remembered */ }
}
