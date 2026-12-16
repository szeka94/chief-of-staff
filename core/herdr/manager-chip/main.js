// The manager chip: the right end of the top bar (the `attention` layout's `manager-chip` block,
// core/bin/attention.py install-layout; docs/design/manager-start.md).
//
//   the manager runs     "👑 manager" and its status (working, idle, needs you); a click shows its tab
//   it has gone a while  Start manager: `cos start --manager` (core/lib/manager_start.py), a fresh
//                        session in its space, in the background. Never by itself: the owner clicks
//   starting             "Starting…", with the start's last log line as the tip
//   the start failed     "Not started", Retry and Log (the start's log, in its own app)
//
// Whether the manager runs is Herdr's to say (agents(), terminals(): no command run for it). Only
// while it doesn't is cos asked (`cos start --manager --status`), every TICK_MS: a start or a
// restart under way, or how the last start ended. Gone for less than GRACE_MS shows neither the
// button nor a failure, so the few seconds of a `cos restart` never offer a second manager.
//
// The mod uses the CLI in the home named by Herdr's cos-home file (Attention's install-mod writes
// it), or by this mod's link.
import { View, div } from "gpui-kit";
import { h_flex } from "gpui-base";
import { exec, agents, terminals, run, appHome, readTextFile, theme, checking } from "herdr";

const NAME = "manager-chip";             // this mod's folder in mods/
const SPACE = "👑 manager";               // where cos starts the manager (core/lib/hub.py MANAGER_SPACE)
const TAB = "manager";
export const TICK_MS = 2000;              // Herdr read, and cos asked while no manager shows, this often
export const GRACE_MS = 10000;            // gone this long before Start manager shows
export const START_MS = 120000;           // a start that shows no manager by then has failed
const WORDS = { working: "working", blocked: "needs you", done: "idle", idle: "idle" };

// The manager's agent as Herdr lists it: in its tab, or a live terminal its hub labelled.
export function managerAgent(list = agents(), terms = terminals()) {
  const inTab = list.find((a) => a.space_name === SPACE && a.tab_name === TAB);
  if (inTab) return inTab;
  const labelled = terms.find((t) => t.state === "live" && t.labels?.["cos.role"] === "manager");
  return labelled ? (list.find((a) => a.address === labelled.address) ?? { address: labelled.address, status: "idle" }) : null;
}

// What the chip shows, from what Herdr and cos say, and how long the manager has been gone.
//   alive: Herdr shows it; cli: the last `--status`; goneFor: ms without it; clickedFor: ms since
//   Start was clicked (null: not clicked); startError: why the click's command failed; error: why
//   cos couldn't be asked.
export function face({ alive, cli, goneFor, clickedFor, startError, error }) {
  if (alive) return { kind: "alive", status: alive.status, terminal: alive.address };
  if (startError) return { kind: "failed", why: startError, log: cli?.log };
  if (error) return { kind: "unknown", why: error };
  const state = cli?.state;
  if (state === "running" || state === "starting") return { kind: "starting", line: cli.line || "" };
  if (state === "down" && cli.failed) return { kind: "failed", why: cli.why || cli.line || "", log: cli.log };
  if (clickedFor !== null && clickedFor !== undefined) {
    if (clickedFor < START_MS) return { kind: "starting", line: cli?.line || "" };
    return { kind: "failed", why: "no manager came up in 2 minutes", log: cli?.log };
  }
  if (goneFor < GRACE_MS || !cli) return { kind: "waiting" };
  return { kind: "start" };
}

function lastLine(text) {
  const lines = String(text || "").split("\n").map((l) => l.trim()).filter(Boolean);
  return lines[lines.length - 1] || "";
}

async function chipHome() {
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
  if (r.code !== 0 || !target.endsWith(`/core/herdr/${NAME}`)) {
    throw new Error("this mod isn't linked from a chief-of-staff home (core/bin/attention.py install-mod there)");
  }
  return target.slice(0, -`/core/herdr/${NAME}`.length) || "/";
}

export default class ManagerChip extends View {
  init(_props, cx) {
    this.goneSince = null;        // when the manager was first seen gone (Date.now ms)
    this.clicked = null;          // when Start was clicked, until a manager shows or a failure is told
    this.cli = null;              // the last `cos start --manager --status`
    this.error = null;            // why the CLI couldn't be asked
    this.startError = null;       // why Start's command failed, until the next click
    this.asking = false;
    this.cos = null;              // <home>/core/bin/cos.py
    if (checking()) return;
    cx.spawn(async (cx) => {
      try {
        this.cos = `${await chipHome()}/core/bin/cos.py`;
      } catch (e) {
        this.error = String(e?.message ?? e);
      }
      await this.tick(cx);
    });
    cx.timer.every(TICK_MS, (cx) => this.tick(cx));
  }

  // Read Herdr; while no manager shows, ask cos what it knows.
  async tick(cx) {
    const alive = managerAgent();
    if (alive) {
      Object.assign(this, { goneSince: null, clicked: null, cli: null, error: null, startError: null });
      cx.notify();
      return;
    }
    this.goneSince ??= Date.now();
    if (this.cos && !this.asking) {
      this.asking = true;
      try {
        const r = await exec("python3", [this.cos, "start", "--manager", "--status"], { timeout: 30000 });
        if (r.code !== 0) throw new Error(lastLine(r.stderr || r.stdout) || `cos exited ${r.code}`);
        this.cli = JSON.parse(r.stdout);
        this.error = null;
        if (this.cli.state === "down" && this.cli.failed) this.clicked = null;
      } catch (e) {
        this.error = String(e?.message ?? e);
      } finally {
        this.asking = false;
      }
    }
    cx.notify();
  }

  face() {
    const now = Date.now();
    return face({
      alive: managerAgent(),
      cli: this.cli,
      goneFor: this.goneSince === null ? 0 : now - this.goneSince,
      clickedFor: this.clicked === null ? null : now - this.clicked,
      startError: this.startError,
      error: this.error,
    });
  }

  // Start manager (and Retry): one `cos start --manager`; a second click while it starts does nothing.
  start(cx) {
    if (!this.cos || this.face().kind === "starting") return;
    this.clicked = Date.now();
    this.startError = null;
    this.cli = null;
    cx.spawn(async (cx) => {
      try {
        const r = await exec("python3", [this.cos, "start", "--manager"], { timeout: 30000 });
        if (r.code !== 0) throw new Error(lastLine(r.stderr || r.stdout) || `cos start exited ${r.code}`);
      } catch (e) {
        this.startError = String(e?.message ?? e);
        this.clicked = null;
      }
      await this.tick(cx);
    });
    cx.notify();
  }

  render(_cx) {
    const t = theme();
    const f = this.face();
    const chip = h_flex().id(NAME).size_full().pt(8).px(10).gap(6).items_center().justify_end().bg(t.chrome)
      .text_size(12).text_color(t.muted);
    const button = (id, label, tip, action, color) => div().id(id).h(24).px(8).flex_none().flex().items_center()
      .rounded(6).text_color(color).cursor_pointer().hover((s) => s.bg(t.hover)).tooltip(tip)
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_click((_e, cx) => action(cx)).child(label);
    if (f.kind === "alive") {
      const color = f.status === "working" ? t.working : f.status === "blocked" ? t.blocked : t.idle;
      return chip.child(h_flex().id(`${NAME}-show`).h(24).px(8).gap(6).items_center().rounded(6).cursor_pointer()
        .hover((s) => s.bg(t.hover)).tooltip("Show the manager's tab")
        .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
        .on_click(() => run("agent.focus", { terminal: f.terminal }))
        .child(div().flex_none().size(7).rounded_full().bg(color))
        .child(div().text_color(t.foreground).child("👑 manager"))
        .child(div().text_color(f.status === "blocked" ? t.blocked : t.dim).child(WORDS[f.status] || f.status || "")));
    }
    if (f.kind === "starting") {
      return chip.child(div().id(`${NAME}-starting`).text_color(t.dim)
        .tooltip(f.line || "Starting a fresh manager session").child("Starting the manager…"));
    }
    if (f.kind === "start") {
      return chip.child(button(`${NAME}-start`, "Start manager",
        "No manager runs: start a fresh one in its space (it picks up from its records)",
        (cx) => this.start(cx), t.accent));
    }
    if (f.kind === "failed") {
      return chip
        .child(div().id(`${NAME}-failed`).text_color(t.blocked).tooltip(f.why || "The start failed").child("Not started"))
        .child(button(`${NAME}-retry`, "Retry", "Start a fresh manager again", (cx) => this.start(cx), t.accent))
        .when(Boolean(f.log), (el) => el.child(button(`${NAME}-log`, "Log", `Open ${f.log}`,
          () => { exec("xdg-open", [f.log]).catch(() => {}); }, t.dim)));
    }
    if (f.kind === "unknown") {
      return chip.child(div().id(`${NAME}-unknown`).text_color(t.dim).tooltip(f.why).child("👑 manager ?"));
    }
    return chip.child(div().id(`${NAME}-waiting`).text_color(t.dim).child("👑 manager …"));
  }
}
