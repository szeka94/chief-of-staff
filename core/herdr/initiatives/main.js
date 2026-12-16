// The Initiatives list: the sidebar's list of spaces, under the name the owner uses for them, with the
// manager's space left out (it has its own block above, the manager chip in its sidebar shape). The
// `attention` layout's `spaces` block (core/bin/attention.py install-layout; docs/design/attention.md,
// "The window").
//
//   a row per space but the manager's, in Herdr's order: its colour mark (the one Herdr's own list
//   gives it), its name, and "needs you" when an agent in it waits on the owner (a dot while one works
//   or has finished unseen). A click shows the space; a right click opens Herdr's own space menu
//   (rename, colour, close). + makes a new space.
//   a space opened for an initiative (a ticket run's, on a worktree of its repo) sits indented under
//   that initiative's own space, as the hub places its agents (`cos spaces --json`, asked every
//   ASK_MS, and when the spaces change). Until cos answers, or when it can't, the list is flat.
//   a folded sidebar (the rail): the marks only, with the status as a dot.
//   keys (keys.json: `initiatives.next`, `initiatives.prev`): the next or previous space in this list's
//   order, a ticket's space after its initiative's, wrapping around and never landing on the manager's
//   space (it has a key of its own). From the manager's space, next is the first and prev the last.
//
// Herdr's list (sheet-side) takes no heading or filter, and a mod can't import another mod's files,
// so this is a small list of our own. It leaves out what the owner's window doesn't use: drag to
// reorder, worktrees nested under their repo, machine groups.
import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { spaces, terminals, run, theme, layout, layoutOptions, shared, openOverlay, window, exec, appHome, readTextFile, checking,
  nextCommand } from "herdr";

export const MANAGER_SPACE = "👑 manager";  // core/lib/hub.py MANAGER_SPACE
export const TITLE = "Initiatives";
const NAME = "initiatives";                   // this mod's folder in mods/
export const ASK_MS = 10000;                  // cos asked whose each space is this often,
export const LOOK_MS = 2000;                  // and as soon as a look this often sees the spaces change
const RAIL = 160;                             // px: narrower, the sidebar is a rail (Herdr's own threshold)
const DEFAULT_COLOR = "ansi6";               // Herdr's first palette colour, for a space it hasn't coloured
const WORDS = { blocked: "needs you" };
// A leading emoji stays whole (a flag, a keycap, a joined sequence).
const EMOJI = /^(?:\p{Regional_Indicator}{2}|(?:\p{Emoji_Presentation}|\p{Extended_Pictographic}️?)(?:‍\p{Extended_Pictographic}️?)*)/u;

// The spaces the list shows: all but the manager's (by its name, or a live terminal its hub labelled).
export function initiatives(list = spaces(), terms = terminals()) {
  const managers = new Set(terms.filter((t) => t.state === "live" && t.labels?.["cos.role"] === "manager")
    .map((t) => t.space).filter(Boolean));
  return list.filter((s) => s.name !== MANAGER_SPACE && !managers.has(s.id));
}

// The list in order, each row {space, nested}: an initiative's own space, then the spaces opened for it
// (owners: `cos spaces --json`, by space id). A space whose initiative has no own space open, or
// that is nobody's, stands on its own.
export function arrange(list, owners = {}) {
  const ownOf = {};
  for (const s of list) {
    const o = owners[s.id];
    if (o?.own && o.initiative) ownOf[o.initiative] ??= s.id;
  }
  const under = {};
  const top = [];
  for (const s of list) {
    const o = owners[s.id];
    const parent = o && !o.own && o.initiative ? ownOf[o.initiative] : undefined;
    if (parent && parent !== s.id) (under[parent] ??= []).push(s);
    else top.push(s);
  }
  return top.flatMap((s) => [{ space: s, nested: false }, ...(under[s.id] ?? []).map((c) => ({ space: c, nested: true }))]);
}

// The space `by` steps (1 next, -1 prev) from the one shown, in the list's order, wrapping around; from
// a space the list leaves out (the manager's), next is the first and prev the last. Null: the list is
// empty, or the step lands where it started.
export function step(rows, by) {
  const list = rows.map((r) => r.space);
  if (list.length === 0) return null;
  const at = list.findIndex((s) => s.active);
  const to = at < 0 ? (by > 0 ? 0 : list.length - 1) : (at + by + list.length) % list.length;
  return to === at ? null : list[to].id;
}

// The home whose CLI says whose each space is: Herdr's cos-home file (Attention's install-mod
// writes it), else where this mod's link points.
async function cosHome() {
  const pointer = await readTextFile(`${appHome()}/cos-home`);
  if (pointer !== null) {
    const home = pointer.replace(/\r?\n$/, "");
    if (!home.startsWith("/") || /[\r\n\0]/.test(home)) throw new Error("cos-home must name one absolute home path");
    return home;
  }
  const mods = `${appHome()}/mods`;
  const r = await exec("readlink", [`${mods}/${NAME}`]);
  const dir = r.stdout.replace(/\n$/, "").replace(/\/+$/, "");
  const target = dir.startsWith("/") ? dir : `${mods}/${dir}`;
  if (r.code !== 0 || !target.endsWith(`/core/herdr/${NAME}`)) throw new Error("not linked from a chief-of-staff home");
  return target.slice(0, -`/core/herdr/${NAME}`.length) || "/";
}

// The colour Herdr gave the space (shared "space.colors": a theme colour's name, or #rrggbb).
export function fill(t, id, colors = shared("space.colors") ?? {}) {
  const c = colors[id];
  return typeof c === "string" && /^#[0-9a-f]{6}$/i.test(c) ? c : t[c ?? DEFAULT_COLOR] ?? t[DEFAULT_COLOR];
}

function sidebarWidth(node = layout()) {
  if (node?.id === "sidebar") return node.size?.px;
  for (const child of node?.children ?? []) {
    const found = sidebarWidth(child);
    if (found !== undefined) return found;
  }
  return undefined;
}

export default class Initiatives extends View {
  init(_props, cx) {
    this.owners = {};             // space id -> {initiative, own}, from the last `cos spaces --json`
    this.asked = "";              // the space ids it was asked for
    this.at = 0;                  // when it was last asked (Date.now ms)
    this.asking = false;
    this.cos = null;
    if (checking()) return;
    cx.spawn(async () => {
      for (;;) {
        const by = { next: 1, prev: -1 }[await nextCommand()];
        const to = by && step(arrange(initiatives(), this.owners), by);
        if (to) run("space.select", { id: to });
      }
    });
    cx.spawn(async (cx) => {
      try {
        this.cos = `${await cosHome()}/core/bin/cos.py`;
      } catch {
        return;                   // no home: the list stays flat
      }
      await this.ask(cx);
    });
    cx.timer.every(LOOK_MS, (cx) => {
      const changed = spaces().map((s) => s.id).join(" ") !== this.asked;
      if (changed || Date.now() - this.at >= ASK_MS) this.ask(cx);
    });
  }

  async ask(cx) {
    if (!this.cos || this.asking) return;
    this.asking = true;
    this.at = Date.now();
    const ids = spaces().map((s) => s.id).join(" ");
    try {
      const r = await exec("python3", [this.cos, "spaces", "--json"], { timeout: 30000 });
      const rows = r.code === 0 ? JSON.parse(r.stdout) : null;
      if (Array.isArray(rows)) {
        this.owners = Object.fromEntries(rows.map((o) => [o.id, { initiative: o.initiative, own: o.own }]));
        this.asked = ids;
        cx.notify();
      }
    } catch {
      // cos didn't answer: keep what it said last
    } finally {
      this.asking = false;
    }
  }

  menu(s) {
    openOverlay({ mod: "sheet-side", kind: "popup", width: 216, height: 260, props: { menu: "space", space: s.id } });
  }

  mark(t, s, size) {
    const emoji = EMOJI.exec(s.name)?.[0];
    const color = fill(t, s.id);
    if (layoutOptions().space_marks === "letter") {
      return h_flex().size(size + 6).flex_none().rounded(5).bg(color).items_center().justify_center()
        .text_size(10.5).font_bold().text_color("#ffffff").child(emoji ?? ([...s.name][0]?.toUpperCase() ?? "?"));
    }
    return h_flex().w(15).flex_none().items_center().justify_center()
      .child(emoji ? div().text_size(13).child(emoji) : div().size(9).rounded(3).bg(color).opacity(s.active ? 1 : 0.75));
  }

  status(t, s) {
    if (s.status === "blocked") return div().flex_none().text_size(11.5).text_color(t.blocked).child(WORDS.blocked);
    if (s.status === "working" || s.status === "done") return div().flex_none().size(6).rounded_full().bg(t[s.status] ?? t.dim);
    return null;
  }

  row(t, s, nested) {
    const emoji = EMOJI.exec(s.name)?.[0];
    const name = emoji ? s.name.slice(emoji.length).trimStart() : s.name;
    const status = this.status(t, s);
    return h_flex().id(`initiative-${s.id}`).h(nested ? 28 : 30).flex_none().pr(8).pl(nested ? 30 : 8).gap(9)
      .items_center().rounded(7)
      .when(s.active, (el) => el.bg(t.selected))
      .when(!s.active, (el) => el.hover((h) => h.bg(t.hover)))
      .cursor_pointer()
      .on_click(() => run("space.select", { id: s.id }))
      .on_mouse_down("right", () => this.menu(s))
      .child(this.mark(t, s, 12))
      .child(div().flex_1().min_w(0).truncate().text_color(s.active ? t.foreground : t.muted).child(name))
      .when(Boolean(status), (el) => el.child(status));
  }

  cell(t, s) {
    const tip = s.status === "blocked" ? `${s.name}: needs you` : s.name;
    return h_flex().flex_none().justify_center().child(h_flex().id(`initiative-${s.id}`).relative().w(32).h(26)
      .rounded(6).items_center().justify_center()
      .when(s.active, (el) => el.bg(t.selected))
      .when(!s.active, (el) => el.hover((h) => h.bg(t.hover)))
      .on_click(() => run("space.select", { id: s.id }))
      .on_mouse_down("right", () => this.menu(s))
      .tooltip(tip)
      .child(this.mark(t, s, 12))
      .when(s.status === "blocked" || s.status === "done", (el) => el.child(div().absolute().top(3).right(3)
        .size(6).rounded_full().bg(t[s.status] ?? t.dim))));
  }

  render() {
    const t = theme();
    const width = sidebarWidth();
    const narrow = !(typeof width === "number" ? width >= RAIL : true);
    const list = initiatives();
    const rows0 = arrange(list, this.owners);
    const add = h_flex().id("initiatives-new").size(26).flex_none().items_center().justify_center().rounded(7)
      .text_color(t.dim).hover((h) => h.bg(t.hover).text_color(t.foreground)).cursor_pointer().tooltip("New space")
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation()).on_click(() => run("space.new")).child("+");
    const mac = window()?.platform === "macos" && !window()?.fullscreen;
    const search = h_flex().id("initiatives-search").h(28).mx(8).flex_none().items_center().px(9).rounded(7)
      .bg(t.hover).text_color(t.dim).text_size(12.5).cursor_pointer().hover((h) => h.text_color(t.foreground))
      .on_click(() => run("app.palette")).child("Search or run");
    const heading = h_flex().h(30).flex_none().mx(narrow ? 0 : 8).mt(1).px(narrow ? 0 : 8).items_center()
      .text_size(11.5).font_medium().text_color(t.dim)
      .when(narrow, (el) => el.justify_center())
      .when(!narrow, (el) => el.justify_between().child(TITLE))
      .child(add);
    const rows = rows0.map((r) => narrow ? this.cell(t, r.space) : this.row(t, r.space, r.nested));
    return v_flex().size_full().min_h(0).text_size(13)
      .when(mac && !narrow, (el) => el.child(search))
      .child(heading)
      .child(v_flex().id("initiatives-list").flex_1().min_h(0).px(narrow ? 0 : 8).overflow_y_scrollbar()
        .when(!narrow && list.length === 0, (el) => el.child(div().px(8).text_size(12).text_color(t.dim)
          .child("No initiative has a space open.")))
        .children(rows));
  }
}
