// The rich parts of a reply: thinking traces, charts, tables, files, the team, decision cards and the
// shortcut sheet. Both sources draw through these: the scripted one (demo.js) and the live one
// (live.js, whose blocks are the `show` tool's, core/lib/chat/blocks.py). Each draws from the block's
// own data and calls back into the view (`v`) for what a click does; none of them reads or writes
// anything outside the window itself.
import { div, svg, PathBuilder } from "gpui-kit";
import { v_flex, h_flex, Input, TextView, Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "gpui-base";
import { settings, spaces, shared, run, panes, focused, openOverlay, closeOverlay } from "herdr";
import { TEAM, LINKS, TRAFFIC, KIND_COLOR, SHORTCUTS, DEMO_COLORS, stateColor } from "./demo.js";

const ICONS = "mods/chat/icons";
const PALETTE = ["ansi6", "ansi3", "ansi4", "ansi5", "ansi2", "ansi1"];   // the sidebar's space colours
const SPINNER = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"];

export function icon(name, size = 14) {
  return svg(`${ICONS}/${name}.svg`).flex_none().size(size);
}

function hash(text) {
  let h = 0;
  for (const c of String(text)) h = (h * 31 + c.codePointAt(0)) >>> 0;
  return h;
}

// An initiative's colour, as the Attention panel picks it: its Herdr space's sidebar colour (a space
// named after it, shared "space.colors"), else the demo's own for it, else one of the same palette,
// from its name.
export function initiativeColor(initiative, t) {
  const space = spaces().find((s) => s.name === initiative);
  const picked = space && (shared("space.colors") || {})[space.id];
  if (typeof picked === "string" && /^#[0-9a-f]{6}$/i.test(picked)) return picked;
  return t[picked] ?? t[DEMO_COLORS[initiative]] ?? t[PALETTE[hash(initiative || "") % PALETTE.length]];
}

// A person on the demo's team: the owner and the manager have their own colours, everyone else their
// initiative's.
export function memberColor(id, t) {
  const n = TEAM.find((m) => m.id === id);
  if (!n || n.role === "owner") return t.accent;
  if (n.role === "manager") return t.foreground;
  return initiativeColor(n.initiative, t);
}

// The demo's names and colours for a hub row; the live source passes its own (the hub directory's).
const DEMO_WHO = { name: (id) => TEAM.find((n) => n.id === id)?.label || id, color: memberColor };

function mono() {
  return settings()?.font_family || "monospace";
}

function paint(path, color) {
  return globalThis.window.paint_path(path, color).absolute().top(0).left(0).size_full();
}

function card(t) {
  return v_flex().w_full().rounded(12).border_1().border_color(t.border).bg(t.surface).overflow_hidden();
}

function cardHead(t, glyph, title, extra) {
  return h_flex().h(36).px(12).gap(8).items_center().border_b(1).border_color(t.border)
    .child(div().text_color(t.dim).child(icon(glyph)))
    .child(div().flex_1().min_w(0).truncate().text_size(12.5).font_medium().child(title))
    .when(Boolean(extra), (el) => el.child(extra));
}

export function pill(t, text, color) {
  return div().flex_none().px(7).h(18).flex().items_center().rounded(9).border_1().border_color(color)
    .text_color(color).text_size(10.5).font_medium().child(String(text));
}

function button(t, id, label, glyph, onClick, solid = false) {
  return h_flex().id(id).flex_none().h(28).px(10).gap(6).items_center().rounded(7).text_size(12).cursor_pointer()
    .when(solid, (el) => el.bg(t.solid).text_color(t.solid_foreground).hover((s) => s.opacity(0.9)))
    .when(!solid, (el) => el.border_1().border_color(t.input).text_color(t.foreground).hover((s) => s.bg(t.hover)))
    .on_click((_e, cx) => onClick(cx))
    .when(Boolean(glyph), (el) => el.child(icon(glyph, 13)))
    .child(label);
}

// A number as a person reads it: at most two decimals, no trailing zeros.
function num(value) {
  return String(Math.round(value * 100) / 100);
}

function withUnit(value, unit) {
  return unit ? `${num(value)} ${unit}` : num(value);
}

// --- text --------------------------------------------------------------------------------------------

// An agent's Markdown: HTML in it shows as the text it is, never as markup.
export function markdown(id, text, t) {
  return TextView.markdown(id, text).raw_html(false).selectable(true).w_full().text_size(13.5).text_color(t.foreground)
    .on_link_click((url) => openOverlay({ mod: "chat", kind: "popup", at: globalThis.window.mouse_position(),
      width: 205, height: 44, props: { linkUrl: url } }));
}

export function linkActions({ url, overlay }, t) {
  return h_flex().size_full().p(7).gap(6).items_center().justify_center().bg(t.surface)
    .child(button(t, "chat-open-link", "Open link", null, (cx) => {
      cx.open_url(url);
      closeOverlay(overlay);
    }))
    .child(button(t, "chat-copy-link", "Copy link", "copy", (cx) => {
      cx.write_to_clipboard(url);
      closeOverlay(overlay);
    }).tooltip(url));
}

// --- the thinking trace: tool calls and thoughts, live while it works, folded when done ------------

// m.trace: {steps, shown, started, ended, open}; a step is a thought {kind: "think", text} or a tool
// call {kind: "tool", name, args, result, status ("" | "ok" | "error" | "denied"), done}. `started` 0:
// no times known (a transcript without them), so the label counts the calls only.
export function trace(v, m, t) {
  const tr = m.trace;
  const working = m.status === "working";
  // Live while it works unless the owner folded it then (tr.folded); after, folded unless opened.
  const open = working ? !tr.folded : tr.open;
  const tools = tr.steps.filter((s) => s.kind === "tool").length;
  const calls = `${tools} tool call${tools === 1 ? "" : "s"}`;
  const secs = tr.started ? ((tr.ended || Date.now()) - tr.started) / 1000 : null;
  const label = working ? (tr.shown ? stepLabel(tr.steps[tr.shown - 1]) : "Thinking")
    : m.status === "stopped" ? `Stopped after ${(secs ?? 0).toFixed(1)}s`
    : secs !== null ? `Worked for ${secs.toFixed(1)}s · ${calls}` : calls;
  const head = h_flex().id(`trace-${m.id}`).gap(7).items_center().h(24).cursor_pointer().text_size(12)
    .text_color(t.dim).hover((s) => s.text_color(t.foreground))
    .on_click((_e, cx) => {
      if (working) tr.folded = !tr.folded;
      else tr.open = !tr.open;
      cx.notify();
    })
    .child(working ? div().w(14).text_color(t.accent).frames(SPINNER, 80)
      : div().text_color(t.accent).child(icon("spark", 13)))
    .child(div().child(label))
    .child(icon(open ? "chevron-down" : "chevron-right", 13));
  if (!open || !tr.shown) return v_flex().w_full().child(head);
  const steps = v_flex().ml(6).pl(14).py(2).gap(8).border_l(1).border_color(t.border);
  tr.steps.slice(0, tr.shown).forEach((s, n) => {
    const live = working && n === tr.shown - 1 && !s.done;
    if (s.kind === "think") {
      steps.child(div().text_size(12).italic().text_color(t.muted).line_height("18px").child(s.text));
      return;
    }
    const failed = s.status === "error" || s.status === "denied";
    steps.child(v_flex().gap(3)
      .child(h_flex().gap(6).items_center().text_size(12)
        .child(div().text_color(live ? t.accent : failed ? t.blocked : t.dim).child(icon("tool", 12)))
        .child(div().font_family(mono()).text_color(t.foreground).child(s.name))
        .child(div().flex_1().min_w(0).truncate().font_family(mono()).text_size(11).text_color(t.dim).child(s.args || "")))
      .when(live || Boolean(s.result), (el) => el.child(div().pl(18).text_size(11.5)
        .text_color(failed ? t.blocked : live ? t.dim : t.muted).child(live ? "running…" : `→ ${s.result}`))));
  });
  return v_flex().w_full().gap(4).child(head).child(steps);
}

function stepLabel(s) {
  return s.kind === "tool" ? `Calling ${s.name}` : "Thinking";
}

// --- charts: both kinds take data [{label, value}] ----------------------------------------------------

export function chart(v, b, t, key) {
  return b.kind === "line" ? lineChart(b, t, key) : barChart(b, t, key);
}

function barChart(b, t, key) {
  const max = Math.max(...b.data.map((d) => Math.abs(d.value))) || 1;
  const total = b.data.reduce((s, d) => s + d.value, 0);
  const colors = [t.accent, t.ansi4, t.ansi5, t.ansi6];
  const rows = v_flex().p(14).gap(10);
  b.data.forEach((d, n) => {
    const pct = Math.max(2, (Math.abs(d.value) / max) * 100);
    const share = total > 0 && d.value >= 0 ? ` (${Math.round((d.value / total) * 100)}% of the total)` : "";
    rows.child(h_flex().id(`${key}-bar-${n}`).gap(10).items_center().text_size(12)
      .tooltip(`${d.label}: ${withUnit(d.value, b.unit)}${share}`)
      .child(div().w(110).flex_none().truncate().text_color(t.muted).child(d.label))
      .child(div().flex_1().h(14).rounded(4).bg(t.hover)
        .child(div().h_full().w(`${pct}%`).rounded(4).bg(d.value < 0 ? t.blocked : colors[n % colors.length])))
      .child(div().w(64).flex_none().truncate().text_color(t.foreground).font_medium().child(withUnit(d.value, b.unit))));
  });
  return card(t).child(cardHead(t, "chart", b.title, div().text_size(11.5).text_color(t.dim)
    .child(`${withUnit(total, b.unit)} in all`)))
    .child(rows);
}

function lineChart(b, t, key) {
  const values = b.data.map((d) => d.value);
  const top = Math.max(...values), bottom = Math.min(0, ...values);
  const span = (top - bottom) * 1.15 || 1;
  const x = (n) => (values.length > 1 ? (n / (values.length - 1)) * 100 : 50);
  const pts = values.map((val, n) => [x(n), 100 - ((val - bottom) / span) * 100]);
  const at = (p) => [`${p[0]}%`, `${p[1]}%`];
  // Each builder call answers the builder to use next.
  let line = PathBuilder.stroke(2);
  pts.forEach((p, n) => { line = n ? line.line_to(...at(p)) : line.move_to(...at(p)); });
  let area = PathBuilder.fill().move_to(`${pts[0][0]}%`, "100%");
  pts.forEach((p) => { area = area.line_to(...at(p)); });
  area = area.line_to(`${pts[pts.length - 1][0]}%`, "100%").close();
  const plot = div().relative().w_full().h(130);
  for (const g of [25, 50, 75]) plot.child(div().absolute().left(0).w_full().top(`${g}%`).h(1).bg(t.border));
  plot.child(paint(area.build(), `${t.accent}26`)).child(paint(line.build(), t.accent));
  pts.forEach((p, n) => plot.child(div().id(`${key}-pt-${n}`).absolute().left(`${p[0]}%`).top(`${p[1]}%`)
    .child(div().absolute().left(-4).top(-4).size(8).rounded_full().bg(t.background).border_2().border_color(t.accent)
      .tooltip(`${b.data[n].label}: ${withUnit(values[n], b.unit)}`))));
  // The axis names the first, the middle and the last point when there are many.
  const shown = b.data.length <= 8 ? b.data.map((_, n) => n) : [0, Math.floor((b.data.length - 1) / 2), b.data.length - 1];
  const axis = h_flex().justify_between().pt(8).text_size(11).text_color(t.dim);
  shown.forEach((n) => axis.child(div().child(b.data[n].label)));
  const last = b.data[b.data.length - 1];
  return card(t).child(cardHead(t, "chart", b.title, div().text_size(11.5).text_color(t.dim)
    .child(`${last.label}: ${withUnit(last.value, b.unit)}`)))
    .child(v_flex().px(18).pt(16).pb(12).child(plot).child(axis));
}

// --- a sortable table --------------------------------------------------------------------------------

export function table(v, b, t, key) {
  const sort = b.sort || { key: null, desc: false };
  const rows = b.rows.map((r, n) => [n, r]);
  if (sort.key) {
    rows.sort(([, x], [, y]) => {
      const a = x[sort.key] ?? "", c = y[sort.key] ?? "";
      const o = typeof a === "number" && typeof c === "number" ? a - c : String(a).localeCompare(String(c));
      return sort.desc ? -o : o;
    });
  }
  const cell = (c, el) => (c.num || c.pill ? el.w(c.pill ? 96 : 76).flex_none() : el.flex_1().min_w(0));
  const head = TableRow.new(`${key}-head`, 1).flex().h(32).px(12).items_center().gap(8).bg(t.chrome)
    .border_b(1).border_color(t.border);
  b.columns.forEach((c, n) => {
    const on = sort.key === c.key;
    head.child(cell(c, TableHead.new(`${key}-h-${n}`, n + 1).flex().gap(4).items_center().cursor_pointer()
      .text_size(11.5).font_medium().text_color(on ? t.foreground : t.dim).hover((s) => s.text_color(t.foreground))
      .on_click((_e, cx) => {
        b.sort = { key: c.key, desc: on ? !sort.desc : Boolean(c.num) };
        cx.notify();
      })
      .child(c.label).when(on, (el) => el.child(sort.desc ? "↓" : "↑"))));
  });
  const body = TableBody.new().flex().flex_col();
  rows.forEach(([at, r], n) => {
    const row = TableRow.new(`${key}-r-${at}`, n + 2).flex().h(36).px(12).gap(8).items_center()
      .text_size(12.5).hover((s) => s.bg(t.hover)).when(n < rows.length - 1, (el) => el.border_b(1).border_color(t.border));
    b.columns.forEach((c, m) => {
      const value = r[c.key] ?? "";
      const inner = c.pill && value !== "" ? pill(t, value, t[stateColor(value)])
        : div().truncate().text_color(m === 0 ? t.foreground : t.muted).when(m === 0, (el) => el.font_medium())
          .child(typeof value === "number" ? num(value) : String(value));
      row.child(cell(c, TableCell.new(`${key}-c-${at}-${m}`, m + 1).flex().items_center().min_w(0).child(inner)));
    });
    body.child(row);
  });
  const title = b.title || "Table";
  return card(t).child(cardHead(t, "table", title, div().text_size(11.5).text_color(t.dim)
    .child(`${b.rows.length} row${b.rows.length === 1 ? "" : "s"}`)))
    .child(Table.new(key).accessibility_label(title).row_count(b.rows.length + 1).column_count(b.columns.length)
      .flex().flex_col().child(TableHeader.new().child(head)).child(body));
}

// --- files -------------------------------------------------------------------------------------------

// The demo's files are made in the window ({name, mime, content}: Copy, Save…); a live one is a file an
// agent pointed at ({path, note}: Copy path, Open folder). Nothing opens the file itself: a click
// never runs what an agent named.
export function file(v, b, t, key) {
  if (typeof b.path === "string") return pathFile(v, b, t, key);
  const kb = unescape(encodeURIComponent(b.content)).length / 1024;     // UTF-8 bytes
  const size = kb < 1 ? `${Math.round(kb * 1024)} bytes` : `${kb.toFixed(1)} KB`;
  const row = h_flex().p(12).gap(12).items_center()
    .child(div().flex_none().size(36).rounded(8).bg(t.hover).flex().items_center().justify_center()
      .text_color(t.accent).child(icon("file", 18)))
    .child(v_flex().flex_1().min_w(0)
      .child(div().truncate().text_size(13).font_medium().child(b.name))
      .child(div().text_size(11.5).text_color(b.error ? t.blocked : t.dim)
        .child(b.error || (b.saved ? `Saved to ${b.saved}` : `${b.mime} · ${size}`))))
    .child(button(t, `${key}-copy`, b.copied ? "Copied" : "Copy", b.copied ? "check" : "copy", (cx) => v.copy(b, cx)))
    .child(b.saved ? button(t, `${key}-open`, "Open", "file", () => v.openFile(b))
      : button(t, `${key}-save`, "Save…", "download", (cx) => v.save(b, cx), true));
  return card(t).child(row);
}

// A file shown by the doc mod (core/herdr/doc) in a split to the right of this chat's own pane, in the
// tab shown (never a pane focused elsewhere): markdown rendered, a PDF's pages, an image, other text
// as written. One viewer per tab: the next View replaces it. It only reads the file.
// Show a file to the owner. The chat face of a space's view (core/herdr/space-view, props {face: true})
// puts it in that view's viewer, beside the slot (`chat.py view --overlay`); elsewhere it opens in the
// viewer split beside the chat, replacing the one in that tab.
export function viewFile(path, v) {
  if (v?.face && v.source?.overlay) return v.source.overlay(path);
  const tab = focused()?.tab;
  if (!tab) return;
  const here = panes().filter((p) => p.tab === tab);
  for (const p of here) if (p.mod === "doc") run("pane.close", { pane: p.pane });
  const chats = here.filter((p) => p.mod === "chat");
  const chat = chats.find((p) => p.focused) || chats[0];
  run("pane.split", { direction: "right", mod: "doc", props: { path }, ...(chat ? { pane: chat.pane } : {}) });
}

function pathFile(v, b, t, key) {
  const name = b.path.split("/").pop() || b.path;
  const row = h_flex().p(12).gap(12).items_center()
    .child(div().flex_none().size(36).rounded(8).bg(t.hover).flex().items_center().justify_center()
      .text_color(t.accent).child(icon("file", 18)))
    .child(v_flex().id(`${key}-name`).flex_1().min_w(0).cursor_pointer().on_click(() => viewFile(b.path, v))
      .child(div().truncate().text_size(13).font_medium().hover((s) => s.text_color(t.accent)).child(name))
      .when(Boolean(b.note), (el) => el.child(div().text_size(12).text_color(t.muted).child(b.note)))
      .child(div().truncate().font_family(mono()).text_size(11).text_color(t.dim).child(b.path)))
    .child(button(t, `${key}-view`, "View", "file", () => viewFile(b.path, v), true))
    .child(button(t, `${key}-copy`, b.copied ? "Copied" : "Copy path", b.copied ? "check" : "copy", (cx) => v.copy(b, cx)))
    .child(button(t, `${key}-folder`, "Open folder", "file", () => v.openFolder(b.path)));
  return card(t).child(row);
}

// --- the team: who talks to whom on the hub (the demo's drawing) ------------------------------------

// The team drawn in a w×h box: links, people, and (`flow`) a message on its way along one link.
export function teamGraph(t, w, h, key, flow) {
  const pos = Object.fromEntries(TEAM.map((n) => [n.id, [n.x * w, n.y * h]]));
  const box = div().relative().w(w).h(h).flex_none();
  let links = PathBuilder.stroke(1.5);
  for (const [a, b] of LINKS) links = links.move_to(...pos[a]).line_to(...pos[b]);
  box.child(paint(links.build(), t.border));
  if (flow) {
    const hot = PathBuilder.stroke(2.5).move_to(...pos[flow.from]).line_to(...pos[flow.to]).build();
    box.child(paint(hot, t[KIND_COLOR[flow.kind]] || t.accent));
    // The message itself, under the people: it shows on its way, not once it has arrived.
    const [x, y] = pos[flow.arrived ? flow.to : flow.from];
    box.child(div().id(`${key}-flow-${flow.n}`).absolute().left(x - 5).top(y - 5).size(10).rounded_full()
      .bg(t[KIND_COLOR[flow.kind]] || t.accent)
      .transition("left", { duration: 900, easing: "ease-in-out" })
      .transition("top", { duration: 900, easing: "ease-in-out" }));
  }
  for (const n of TEAM) {
    const active = flow && (flow.from === n.id || flow.to === n.id);
    const color = memberColor(n.id, t);
    box.child(div().absolute().left(pos[n.id][0]).top(pos[n.id][1])
      .child(h_flex().absolute().left(-55).top(-12).w(110).justify_center()
        .child(h_flex().id(`${key}-n-${n.id}`).h(24).px(8).gap(5).items_center().rounded(12).border_1()
          .border_color(active ? color : t.border).bg(t.background).text_size(11).tooltip(n.role)
          .text_color(active ? t.foreground : t.muted)
          .child(div().size(7).rounded_full().bg(color)).child(n.label))));
  }
  return box;
}

// One hub message: from → to, its kind and title. `who` names and colours the ends.
export function trafficRow(t, m, key, when, who = DEMO_WHO) {
  const color = t[KIND_COLOR[m.kind]] || t.accent;
  return v_flex().id(key).gap(3).py(6)
    .child(h_flex().gap(6).items_center().text_size(11.5)
      .child(div().text_color(who.color(m.from, t)).font_medium().child(who.name(m.from)))
      .child(div().text_color(t.dim).child("→"))
      .child(div().text_color(who.color(m.to, t)).font_medium().child(who.name(m.to)))
      .child(pill(t, m.kind, color))
      .child(div().flex_1())
      .when(Boolean(when), (el) => el.child(div().text_size(10.5).text_color(t.dim).child(when))))
    .child(div().text_size(12).text_color(t.muted).truncate().child(m.title));
}

export function team(v, b, t, key) {
  const recent = v_flex().px(14).pb(8);
  TRAFFIC.slice(0, 5).forEach((m, n) => recent.child(trafficRow(t, m, `${key}-t-${n}`, null)));
  return card(t).child(cardHead(t, "users", "Who talks to whom",
    div().text_size(11.5).text_color(t.dim).child(`${TRAFFIC.length} messages today`)))
    .child(h_flex().justify_center().py(10).child(teamGraph(t, 420, 230, key, null)))
    .child(div().px(14).pt(4).text_size(11).font_medium().text_color(t.dim).child("Latest"))
    .child(recent);
}

// --- a decision, answered in the chat ----------------------------------------------------------------

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// When an item was raised, with its date: "Dec 16 12:07", or "Mar 1 2025 09:30" before this year.
export function raisedAt(stamp, now = new Date()) {
  const ms = Date.parse(stamp || "");
  if (Number.isNaN(ms)) return "";
  const d = new Date(ms);
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  const year = d.getFullYear() === now.getFullYear() ? "" : ` ${d.getFullYear()}`;
  return `${MONTHS[d.getMonth()]} ${d.getDate()}${year} ${hm}`;
}

// A pill to pick (a question's option, or an option kept for Submit): solid when picked.
function choice(t, id, label, on, onClick) {
  return div().id(id).h(28).px(12).flex_none().flex().items_center().rounded(14).border_1().text_size(12)
    .cursor_pointer().border_color(on ? t.accent : t.input).bg(on ? t.accent : t.background)
    .text_color(on ? t.background : t.foreground).on_click((_e, cx) => onClick(cx)).child(label);
}

function field(t, id, state) {
  return div().id(id).h(32).px(10).flex().items_center().rounded(8).border_1().border_color(t.input).cursor_text()
    .child(Input.new(state).w_full().text_size(12.5).text_color(t.foreground));
}

// The call a card approves, exactly as the Attention panel shows it: a command's lines as they run,
// or the item's body (a permission prompt's or a pi request's call, fenced). Until it is read, no
// answer is offered.
function approved(b, t, key) {
  const c = b.call;
  if (!c) return div().text_size(12).text_color(b.callError ? t.blocked : t.dim).child(b.callError || "Reading the call…");
  if (c.command !== undefined) {
    return v_flex().id(`${key}-call`).gap(4)
      .child(div().text_size(12).font_medium().text_color(t.accent).child("Exact Bash command"))
      .when(Boolean(c.approves), (el) => el.child(div().text_size(12).text_color(t.dim)
        .child(`“${c.approves}” allows this command once for ${c.minutes} minutes.`)))
      .child(v_flex().p(8).rounded(8).bg(t.surface).font_family(mono()).text_size(12)
        .children(c.command.split("\n").map((line) => div().child(line || " "))));
  }
  return v_flex().id(`${key}-call`).gap(4)
    .child(markdown(`${key}-call-${c.updated}`, c.text || "(nothing shown)", t));
}

// An item with neither options nor questions is answered in words, in its note…
export function wordsOnly(b) {
  return !b.options?.length && !b.questions?.length && !noAnswer(b);
}

// …unless it is an error: that one asks for something to be done, not for an answer. Done tells its
// agent it was (attention.py check_answer takes it with no note); Dismiss drops it.
export function noAnswer(b) {
  return b.kind === "error" && !b.options?.length && !b.questions?.length;
}

// The answer part of a card, as the Attention panel offers it: the options as buttons (one click
// sends); with questions, a pill row for each (and a box where it takes words), the options as pills,
// and Submit; an error with neither, Done and Dismiss; any other item with neither, a box and Send.
function answers(v, b, t, key) {
  const part = v_flex().gap(10).pt(2);
  const questions = b.questions || [], options = b.options || [];
  if (noAnswer(b)) {
    return part.child(h_flex().gap(8)
      .child(button(t, `${key}-done`, "Done", null, (cx) => v.source.doneCard(b, cx), true))
      .child(button(t, `${key}-dismiss`, "Dismiss", null, (cx) => v.source.dismissCard(b, cx), false)));
  }
  if (!questions.length && options.length) {
    const row = h_flex().gap(8).flex_wrap();
    options.forEach((o, n) => row.child(button(t, `${key}-o-${n}`, o, null, (cx) => v.answer(b, o, cx), n === 0)));
    return part.child(row);
  }
  questions.forEach((q, n) => {
    const block = v_flex().gap(6).child(div().text_size(12.5).child(q.text || ""));
    if (q.options?.length) {
      const row = h_flex().gap(6).flex_wrap();
      q.options.forEach((o, m) => row.child(choice(t, `${key}-q${n}-${m}`, o, b.picks?.[q.id] === o,
        (cx) => v.source.pick(b, q.id, o, cx))));
      block.child(row);
    }
    if (q.free && b.inputs?.[q.id]) block.child(field(t, `${key}-q${n}-text`, b.inputs[q.id]));
    part.child(block);
  });
  if (questions.length && options.length) {
    const row = h_flex().gap(6).flex_wrap();
    options.forEach((o, n) => row.child(choice(t, `${key}-o-${n}`, o, b.choice === o, (cx) => v.answer(b, o, cx))));
    part.child(row);
  }
  if (!questions.length && b.inputs?.[""]) part.child(field(t, `${key}-text`, b.inputs[""]));
  return part.child(h_flex().child(button(t, `${key}-submit`, questions.length ? "Submit" : "Send", null,
    (cx) => v.source.submitCard(b, cx), true)));
}

// b: an Attention item ({kind, initiative, title, about, decide?, recommendation?, created?, options,
// questions?}) plus what the window keeps on it: answered (what was sent), result (what the CLI
// said), busy, error; picks and inputs (its questions' answers); and for one that approves a call,
// `prompt` and the `call` itself (live.js cardOf).
export function decision(v, b, t, key) {
  const color = t[KIND_COLOR[b.kind]] || t.accent;
  const body = v_flex().p(14).gap(10)
    .child(h_flex().gap(6).child(pill(t, b.kind || "decision", color))
      .when(Boolean(b.initiative), (el) => el.child(pill(t, b.initiative, t.dim))))
    .child(div().text_size(14).font_semibold().child(b.title || ""))
    .when(Boolean(b.about), (el) => el.child(div().text_size(12.5).line_height("19px").text_color(t.muted).child(b.about)))
    .when(Boolean(b.decide), (el) => el.child(div().text_size(12.5).line_height("19px").child(b.decide)))
    .when(Boolean(b.recommendation), (el) => el.child(div().text_size(12).text_color(t.dim)
      .child(`Recommended: ${b.recommendation}`)))
    .when(Boolean(b.file), (el) => el.child(h_flex().id(`${key}-file`).gap(7).items_center().cursor_pointer()
      .text_size(12).text_color(t.muted).hover((s) => s.text_color(t.accent)).on_click(() => viewFile(b.file, v))
      .child(icon("file", 13)).child(div().truncate().font_family(mono()).child(b.file))
      .child(div().flex_none().text_color(t.accent).child("View"))));
  if (b.prompt && b.call) body.child(approved(b, t, key));      // what it approves, kept once answered
  if (b.answered) {
    body.child(h_flex().gap(7).items_center().pt(2).text_size(12.5)
      .child(div().text_color(t.ansi2).child(icon("check", 14)))
      .child(div().child(b.dropped ? "You dismissed it." : `You answered “${b.answered}”.`))
      .child(div().text_color(t.dim).child(b.result || "")));
  } else {
    if (b.prompt && !b.call) body.child(approved(b, t, key));       // "Reading the call…": no answers yet
    if (!b.prompt || b.call) body.child(answers(v, b, t, key));
    if (b.busy) body.child(div().text_size(12).text_color(t.dim).child("Sending…"));
  }
  if (b.error) body.child(div().text_size(12).text_color(t.blocked).child(b.error));
  const raised = raisedAt(b.created || b.updated);
  const when = raised ? div().id(`${key}-raised`).flex_none().text_size(11.5).text_color(t.dim).child(raised) : null;
  return card(t).border_color(b.answered ? t.border : color).child(cardHead(t, "bell", "Needs you", when)).child(body);
}

// An Attention item named in a `show` call: drawn from the item as the source knows it.
export function attention(v, b, t, key) {
  const item = v.source.item(b.id);
  if (item) return decision(v, item, t, key);
  return card(t).child(cardHead(t, "bell", "Attention item"))
    .child(div().p(14).text_size(12.5).text_color(t.dim).child(`${b.id}: answered, or no longer open.`));
}

// --- the shortcut sheet ------------------------------------------------------------------------------

export function kbd(t, keys) {
  const row = h_flex().gap(4).flex_none();
  keys.split(" + ").forEach((k) => row.child(div().px(6).h(20).flex().items_center().rounded(5).border_1()
    .border_color(t.input).bg(t.background).font_family(mono()).text_size(11).text_color(t.foreground).child(k)));
  return row;
}

export function shortcuts(v, b, t) {
  const list = v_flex().p(12).gap(8);
  for (const [keys, what] of SHORTCUTS) {
    list.child(h_flex().gap(12).items_center().text_size(12.5)
      .child(h_flex().w(110).flex_none().child(kbd(t, keys)))
      .child(div().text_color(t.muted).child(what)));
  }
  return card(t).child(cardHead(t, "keyboard", "Keyboard shortcuts")).child(list);
}

export const BLOCKS = { chart, table, file, attention, team, card: decision, shortcuts };
