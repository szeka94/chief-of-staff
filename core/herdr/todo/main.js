// The TODO pane: the home's TODO.md (core/templates/TODO.md), read-only but for one thing, the Now
// block. Props {initiative?, home?}: in an initiative's space, its name, and the pane shows that
// initiative's items; without one (the manager's space) it shows them all. The home is props.home,
// else the one `cos-home` in Herdr's folder names (chat.py install-mod writes it).
//
// Now is the manager's ordered focus list for today, the items under `## Now`, which the manager
// rewrites as things change. It is shown first, in its order; in an initiative's space only the lines
// tagged with it. The first open line is Next. A click on a line's box ticks it in TODO.md: that line's
// "[ ]" becomes "[x]" and nothing else changes. The file is read again just before the write, and the
// write is refused (and the file shown again) when the line moved or changed since it was shown, or
// the file changed between that read and the write (writeTextFile's expected text). Only a click here
// ticks: the pane has no command that does. A missing or empty `## Now` shows nothing.
//
// Live: the file is read again when anything in the home's top folder changes (watchFolder), and
// every POLL_MS in case a watch can't be had.
import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, TextView } from "gpui-base";
import { props, theme, appHome, readTextFile, writeTextFile, watchFolder, checking } from "herdr";
import { now, mine, next, tick, untagged } from "./list.js";

export const POLL_MS = 15000;     // read again this often, whatever the watch says
export const NOTE_MS = 6000;      // a refused tick says so this long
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
  tickLine(item, cx) {
    if (this.busy) return;
    this.busy = true;
    cx.spawn(async (cx) => {
      try {
        const fresh = await readTextFile(this.path());
        const r = fresh === null ? { refused: `${FILE} is gone` } : tick(fresh, item);
        if (r.refused) {
          this.say(`Not ticked: ${r.refused}. Shown again as it is now.`, cx);
          this.text = fresh;
        } else {
          await writeTextFile(this.path(), r.text, fresh);
          this.text = r.text;
          this.note = null;
        }
      } catch {
        this.say(`Not ticked: ${FILE} changed while it was being written. Shown again as it is now.`, cx);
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
    if (!items.length && !this.note) return root;
    const at = next(items);
    return root
      .child(h_flex().id("todo-now-head").flex_none().h(32).px(14).gap(8).items_center()
        .child(div().font_semibold().child("Now"))
        .child(div().text_color(t.dim).child(at < 0 ? "all done" : `${items.filter((it) => !it.done).length} left`)))
      .when(Boolean(this.note), (el) => el.child(div().id("todo-note").flex_none().mx(10).mb(6).px(8).py(5).rounded(5)
        .bg(t.blocked + "1f").text_size(11.5).text_color(t.blocked).child(this.note)))
      .child(v_flex().id("todo-now").flex_1().min_h(0).overflow_y_scrollbar().px(8).pb(10).gap(2)
        .children(items.map((it, i) => this.row(t, it, i === at))));
  }

  // One Now line: its box, its text (tags dropped in an initiative's space, where they are all its
  // own), and Next on the first open one.
  row(t, it, isNext) {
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
        .child(it.done ? div().line_through().child(text) : text));
  }
}
