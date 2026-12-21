// The Specialists list: a section of the sidebar, under the Initiatives (the `attention` layout's
// `specialists-section` block, core/lib/sidebar.py; docs/GUIDE.md section 17).
//
//   a heading, "Specialists" and how many, that opens and folds the section (folded at first;
//   remembered: shared "specialists.open"; folded, the block shrinks to the heading by layout.resize)
//   a row per specialist class in the manager's store: its name, what it does, and what it takes in
//   the initiative of the space shown (the manager's space: the owner's own):
//     Ready               Run: opens a job as a tab in that space, in the initiative's environment,
//                         and the specialist asks what the job is (`specialist.py open`); with a
//                         setup skill, also ↻ (Set up again: refreshes what it knows of the home)
//     Needs setup         Set up, when the class ships a setup skill: a tab <class>-setup in that
//                         space learns the home and writes its interface (`specialist.py open
//                         --setup`); while it runs, Setting up… and Show (its tab)
//     Waiting for you     Open in Attention: the home binds an MCP server, and its approval waits
//     Check failed        Set up again, when it can; Suspended, or Needs setup without a skill:
//                         what is missing, in the row's tip
//     Not approved        greyed: the class itself waits for the owner's approval
//   the tip also says where else it is ready. A space that is no initiative's shows the classes
//   without a button.
//   a folded sidebar (the rail): one mark, its tip says how many.
//   the palette's "Specialists: list" (specialists.toggle) opens or folds it.
//
// What each class takes is cos's to say: `specialist.py list --json --space <id>`, asked when the
// section opens, when the space shown changes, and every ASK_MS while it is open. It checks again
// a class whose check is stale for that home, so an answer may take a while. The mod holds no class
// names: they come from the home's store.
import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { spaces, agents, run, theme, shared, setShared, layout, exec, appHome, readTextFile, checking, nextCommand }
  from "herdr";

export const TITLE = "Specialists";
const NAME = "specialists";                   // this mod's folder in mods/
export const BLOCK = "specialists-section";   // core/lib/sidebar.py SPECIALISTS
export const OPEN = "specialists.open";       // shared: whether the section is open
export const FOLDED_PX = 30;                  // the heading alone
export const ASK_MS = 15000;
export const LOOK_MS = 1000;                  // how often it looks whether the space shown changed
const RAIL = 160;                             // px: narrower, the sidebar is a rail (Herdr's own threshold)
export const SETUP_TAB = "-setup";            // core/lib/hubtools/specialist_setup.py SUFFIX
export const WORDS = {
  ready: "Ready", setup: "Needs setup", check: "Check failed", approval: "Waiting for you",
  suspended: "Suspended", class: "Not approved",
};

// The home whose CLI lists the classes: Herdr's cos-home file (Attention's install-mod writes it),
// else where this mod's link points.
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

// What a row's tip says: what stands in the way, the brief that asks for it, where else it is ready.
export function tip(c, home) {
  const lines = [c.summary];
  if (c.reason) lines.push(c.reason);
  if (c.task) lines.push(`Brief: ${c.task}`);
  const elsewhere = (c.ready_in ?? []).filter((h) => h !== home);
  if (elsewhere.length) lines.push(`Ready in: ${elsewhere.join(", ")}`);
  if (c.kind === "skills") lines.push("Adds its skills to the sessions of the homes it is ready in.");
  if (c.kind === "background") lines.push("Runs in the background, on a job the manager prepares.");
  if (c.kind === "standing") lines.push("Runs as a part of its initiative (cos run).");
  return lines.filter(Boolean).join("\n");
}

function sidebarWidth(node = layout()) {
  if (node?.id === "sidebar") return node.size?.px;
  for (const child of node?.children ?? []) {
    const found = sidebarWidth(child);
    if (found !== undefined) return found;
  }
  return undefined;
}

export default class Specialists extends View {
  init(_props, cx) {
    this.listed = null;           // the last answer: {space, home, classes}
    this.error = "";              // why the last ask failed
    this.space = "";              // the space id it was asked for
    this.at = 0;                  // when it was last asked (Date.now ms)
    this.asking = false;
    this.starting = {};           // class -> true while its Run is under way
    this.said = {};               // class -> what its last Run said ("" when it opened)
    this.cli = null;
    this.home = null;
    if (checking()) return;
    cx.spawn(async (cx) => {
      for (;;) {
        if ((await nextCommand()) === "toggle") this.toggle(cx);
      }
    });
    cx.spawn(async (cx) => {
      try {
        this.home = await cosHome();
        this.cli = `${this.home}/core/bin/specialist.py`;
      } catch (e) {
        this.error = String(e?.message ?? e);
        cx.notify();
        return;
      }
      await this.ask(cx);
    });
    cx.timer.every(LOOK_MS, (cx) => {
      if (!this.open()) return;
      if (shown() !== this.space || Date.now() - this.at >= ASK_MS) this.ask(cx);
    });
  }

  open() {
    return shared(OPEN) === true;
  }

  toggle(cx) {
    const open = !this.open();
    setShared(OPEN, open);
    run("layout.resize", open ? { id: BLOCK, weight: 1 } : { id: BLOCK, px: FOLDED_PX });
    if (open) this.ask(cx);
    cx.notify();
  }

  async ask(cx) {
    if (!this.cli || this.asking) return;
    this.asking = true;
    this.at = Date.now();
    const space = shown();
    try {
      const r = await exec("python3", [this.cli, "--home", this.home, "list", "--json", "--space", space],
        { timeout: 180000 });
      const answer = JSON.parse(r.stdout || "{}");
      if (r.code === 0 && Array.isArray(answer.classes)) {
        this.listed = answer;
        this.space = space;
        this.error = "";
      } else {
        this.error = answer.error || r.stderr.trim() || `exit ${r.code}`;
      }
    } catch (e) {
      this.error = String(e?.message ?? e);
    } finally {
      this.asking = false;
      cx.notify();
    }
  }

  async start(cx, c, setup = false) {
    const home = this.listed?.home;
    if (!home || this.starting[c.name]) return;
    this.starting[c.name] = true;
    this.said[c.name] = "";
    cx.notify();
    try {
      const args = [this.cli, "--home", this.home, "open", home, c.name, "--json", ...(setup ? ["--setup"] : [])];
      const r = await exec("python3", args, { timeout: 120000 });
      const answer = JSON.parse(r.stdout || "{}");
      this.said[c.name] = answer.ok ? "" : (answer.message || r.stderr.trim() || `exit ${r.code}`);
    } catch (e) {
      this.said[c.name] = String(e?.message ?? e);
    } finally {
      delete this.starting[c.name];
      cx.notify();
    }
    this.ask(cx);
  }

  button(t, id, label, onClick) {
    return h_flex().id(id).flex_none().h(22).px(8).rounded(6).items_center().text_size(11.5)
      .bg(t.hover).text_color(t.foreground).hover((h) => h.bg(t.selected)).cursor_pointer()
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation()).on_click(onClick).child(label);
  }

  end(t, c) {
    if (this.starting[c.name]) return div().flex_none().text_size(11.5).text_color(t.dim).child("Starting…");
    const setting = settingUp(c.name, shown());
    if (setting) {
      return h_flex().flex_none().gap(6).items_center()
        .child(div().text_size(11.5).text_color(t.dim).child("Setting up…"))
        .child(this.button(t, `specialist-show-${c.name}`, "Show", () => run("tab.select", { id: setting.tab })));
    }
    if (c.action === "setup") {
      return this.button(t, `specialist-setup-${c.name}`, c.state === "setup" ? "Set up" : "Set up again",
        (_e, cx) => this.start(cx, c, true));
    }
    if (c.action === "run" && c.setup) {
      return h_flex().flex_none().gap(4).items_center()
        .child(this.button(t, `specialist-resetup-${c.name}`, "↻", (_e, cx) => this.start(cx, c, true))
          .tooltip("Set up again: refresh what it knows of this initiative"))
        .child(this.button(t, `specialist-run-${c.name}`, "Run", (_e, cx) => this.start(cx, c)));
    }
    if (c.action === "run") return this.button(t, `specialist-run-${c.name}`, "Run", (_e, cx) => this.start(cx, c));
    if (c.action === "attention") {
      return this.button(t, `specialist-attention-${c.name}`, "Open in Attention", () => run("attention.toggle"));
    }
    if (!c.state || c.kind !== "job" && c.state === "ready") return null;
    return div().flex_none().text_size(11.5).text_color(c.state === "class" ? t.dim : t.muted)
      .child(WORDS[c.state] ?? c.state);
  }

  row(t, c) {
    const said = this.said[c.name];
    const greyed = c.state === "class" || c.kind === "broken";
    return v_flex().id(`specialist-${c.name}`).flex_none().px(8).py(5).gap(2).rounded(7)
      .when(greyed, (el) => el.opacity(0.55))
      .hover((h) => h.bg(t.hover))
      .tooltip(tip(c, this.listed?.home))
      .child(h_flex().gap(8).items_center()
        .child(div().flex_1().min_w(0).truncate().text_color(t.foreground).child(c.name))
        .child(this.end(t, c) ?? div()))
      .child(div().truncate().text_size(11.5).text_color(t.dim).child(c.summary))
      .when(Boolean(said), (el) => el.child(div().text_size(11.5).text_color(t.blocked).child(said)));
  }

  heading(t, count) {
    const open = this.open();
    return h_flex().id("specialists-heading").h(FOLDED_PX).flex_none().mx(8).px(8).gap(6).items_center()
      .text_size(11.5).font_medium().text_color(t.dim).cursor_pointer().hover((h) => h.text_color(t.foreground))
      .on_click((_e, cx) => this.toggle(cx))
      .child(open ? "▾" : "▸")
      .child(div().flex_1().child(TITLE))
      .when(count !== null, (el) => el.child(String(count)));
  }

  render() {
    const t = theme();
    const width = sidebarWidth();
    const classes = this.listed?.classes ?? null;
    if (typeof width === "number" && width < RAIL) {
      const n = classes ? `${classes.length} specialists` : TITLE;
      return h_flex().id("specialists-rail").size_full().justify_center().items_center().text_color(t.dim)
        .tooltip(`${n}: widen the sidebar to see them`).child("◆");
    }
    const body = () => {
      if (classes === null) return div().px(16).text_size(12).text_color(t.dim).child(this.error || "Asking cos…");
      if (classes.length === 0) {
        return div().px(16).text_size(12).text_color(t.dim).child("No specialist classes in the store.");
      }
      const where = this.listed.home
        ? null
        : div().px(16).pb(4).text_size(12).text_color(t.dim).child("Show an initiative's space to run one.");
      return v_flex().id("specialists-list").flex_1().min_h(0).px(8).overflow_y_scrollbar()
        .when(Boolean(where), (el) => el.child(where))
        .children(classes.map((c) => this.row(t, c)));
    };
    return v_flex().size_full().min_h(0).text_size(13)
      .child(this.heading(t, classes ? classes.length : null))
      .when(this.open(), (el) => el.child(body()));
  }
}

function shown() {
  return spaces().find((s) => s.active)?.id ?? "";
}

// The setup tab of a class running in the space shown (its agent), if any.
export function settingUp(name, space, list = agents()) {
  return list.find((a) => a.space === space && a.tab_name === `${name}${SETUP_TAB}`) ?? null;
}
