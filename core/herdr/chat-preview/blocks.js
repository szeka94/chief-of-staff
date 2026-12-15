// The rich parts of a reply: thinking traces, charts, tables, files, the team, decision cards and the
// shortcut sheet. Each draws from the block's own data and calls back into the view (`v`) for what a
// click does; none of them reads or writes anything outside the window.
import { div, svg, PathBuilder } from "gpui-kit";
import { v_flex, h_flex, TextView, Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "gpui-base";
import { settings, spaces, shared } from "herdr";
import { TEAM, LINKS, TRAFFIC, KIND_COLOR, SHORTCUTS, DEMO_COLORS, stateColor } from "./demo.js";

const ICONS = "mods/chat-preview/icons";
const PALETTE = ["ansi6", "ansi3", "ansi4", "ansi5", "ansi2", "ansi1"];   // the sidebar's space colours
const SPINNER = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"];

export function icon(name, size = 14) {
  return svg(`${ICONS}/${name}.svg`).flex_none().size(size);
}

function hash(text) {
  let h = 0;
  for (const c of text) h = (h * 31 + c.codePointAt(0)) >>> 0;
  return h;
}

// An initiative's colour, as the Attention panel picks it: its Herdr space's sidebar colour (a space
// named after it, shared "space.colors"), else the demo's own for it, else one of the same palette,
// from its name.
export function initiativeColor(initiative, t) {
  const space = spaces().find((s) => s.name === initiative);
  const picked = space && (shared("space.colors") || {})[space.id];
  if (typeof picked === "string" && /^#[0-9a-f]{6}$/i.test(picked)) return picked;
  return t[picked] ?? t[DEMO_COLORS[initiative]] ?? t[PALETTE[hash(initiative) % PALETTE.length]];
}

// A person on the team: the owner and the manager have their own colours, everyone else their initiative's.
export function memberColor(id, t) {
  const n = TEAM.find((m) => m.id === id);
  if (!n || n.role === "owner") return t.accent;
  if (n.role === "manager") return t.foreground;
  return initiativeColor(n.initiative, t);
}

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
    .text_color(color).text_size(10.5).font_medium().child(text);
}

function button(t, id, label, glyph, onClick, solid = false) {
  return h_flex().id(id).flex_none().h(28).px(10).gap(6).items_center().rounded(7).text_size(12).cursor_pointer()
    .when(solid, (el) => el.bg(t.solid).text_color(t.solid_foreground).hover((s) => s.opacity(0.9)))
    .when(!solid, (el) => el.border_1().border_color(t.input).text_color(t.foreground).hover((s) => s.bg(t.hover)))
    .on_click((_e, cx) => onClick(cx))
    .when(Boolean(glyph), (el) => el.child(icon(glyph, 13)))
    .child(label);
}

// --- text --------------------------------------------------------------------------------------------

export function markdown(id, text, t) {
  return TextView.markdown(id, text).selectable(true).w_full().text_size(13.5).text_color(t.foreground);
}

// --- the thinking trace: cos tool calls and thoughts, live while it works, folded when done --------

export function trace(v, m, t) {
  const tr = m.trace;
  const working = m.status === "working";
  const open = working || tr.open;
  const tools = tr.steps.filter((s) => s.kind === "tool").length;
  const secs = ((tr.ended || Date.now()) - tr.started) / 1000;
  const label = working ? (tr.shown ? stepLabel(tr.steps[tr.shown - 1]) : "Thinking")
    : m.status === "stopped" ? `Stopped after ${secs.toFixed(1)}s`
    : `Worked for ${secs.toFixed(1)}s · ${tools} tool call${tools === 1 ? "" : "s"}`;
  const head = h_flex().id(`trace-${m.id}`).gap(7).items_center().h(24).cursor_pointer().text_size(12)
    .text_color(t.dim).hover((s) => s.text_color(t.foreground))
    .on_click((_e, cx) => { tr.open = !tr.open; cx.notify(); })
    .child(working ? div().w(14).text_color(t.accent).frames(SPINNER, 80)
      : div().text_color(t.accent).child(icon("spark", 13)))
    .child(div().child(label))
    .when(!working, (el) => el.child(icon(open ? "chevron-down" : "chevron-right", 13)));
  if (!open || !tr.shown) return v_flex().w_full().child(head);
  const steps = v_flex().ml(6).pl(14).py(2).gap(8).border_l(1).border_color(t.border);
  tr.steps.slice(0, tr.shown).forEach((s, n) => {
    const live = working && n === tr.shown - 1 && !s.done;
    if (s.kind === "think") {
      steps.child(div().text_size(12).italic().text_color(t.muted).line_height("18px").child(s.text));
      return;
    }
    steps.child(v_flex().gap(3)
      .child(h_flex().gap(6).items_center().text_size(12)
        .child(div().text_color(live ? t.accent : t.dim).child(icon("tool", 12)))
        .child(div().font_family(mono()).text_color(t.foreground).child(s.name))
        .child(div().flex_1().min_w(0).truncate().font_family(mono()).text_size(11).text_color(t.dim).child(s.args)))
      .child(div().pl(18).text_size(11.5).text_color(live ? t.dim : t.muted)
        .child(live ? "running…" : `→ ${s.result}`)));
  });
  return v_flex().w_full().gap(4).child(head).child(steps);
}

function stepLabel(s) {
  return s.kind === "tool" ? `Calling ${s.name}` : "Thinking";
}

// --- charts ------------------------------------------------------------------------------------------

export function chart(v, b, t, key) {
  return b.kind === "line" ? lineChart(b, t, key) : barChart(b, t, key);
}

function barChart(b, t, key) {
  const max = Math.max(...b.data.map((d) => d.value));
  const total = b.data.reduce((s, d) => s + d.value, 0);
  const colors = [t.accent, t.ansi4, t.ansi5, t.ansi6];
  const rows = v_flex().p(14).gap(10);
  b.data.forEach((d, n) => {
    const pct = Math.max(2, (d.value / max) * 100);
    rows.child(h_flex().id(`${key}-bar-${n}`).gap(10).items_center().text_size(12)
      .tooltip(`${d.label}: ${d.value} ${b.unit || ""} (${Math.round((d.value / total) * 100)}% of the week)`)
      .child(div().w(110).flex_none().truncate().text_color(t.muted).child(d.label))
      .child(div().flex_1().h(14).rounded(4).bg(t.hover)
        .child(div().h_full().w(`${pct}%`).rounded(4).bg(colors[n % colors.length])))
      .child(div().w(44).flex_none().text_color(t.foreground).font_medium().child(`${d.value} ${b.unit || ""}`)));
  });
  return card(t).child(cardHead(t, "chart", b.title, div().text_size(11.5).text_color(t.dim).child(`${total} ${b.unit} in all`)))
    .child(rows);
}

function lineChart(b, t, key) {
  const { labels, values } = b.data;
  const max = Math.max(...values) * 1.15;
  const pts = values.map((val, n) => [(n / (values.length - 1)) * 100, 100 - (val / max) * 100]);
  const at = (p) => [`${p[0]}%`, `${p[1]}%`];
  // Each builder call answers the builder to use next.
  let line = PathBuilder.stroke(2);
  pts.forEach((p, n) => { line = n ? line.line_to(...at(p)) : line.move_to(...at(p)); });
  let area = PathBuilder.fill().move_to("0%", "100%");
  pts.forEach((p) => { area = area.line_to(...at(p)); });
  area = area.line_to("100%", "100%").close();
  const plot = div().relative().w_full().h(130);
  for (const g of [25, 50, 75]) plot.child(div().absolute().left(0).w_full().top(`${g}%`).h(1).bg(t.border));
  plot.child(paint(area.build(), `${t.accent}26`)).child(paint(line.build(), t.accent));
  pts.forEach((p, n) => plot.child(div().id(`${key}-pt-${n}`).absolute().left(`${p[0]}%`).top(`${p[1]}%`)
    .child(div().absolute().left(-4).top(-4).size(8).rounded_full().bg(t.background).border_2().border_color(t.accent)
      .tooltip(`${labels[n]}: ${values[n]} messages`))));
  const axis = h_flex().justify_between().pt(8).text_size(11).text_color(t.dim);
  labels.forEach((l) => axis.child(div().child(l)));
  const sum = values.reduce((s, x) => s + x, 0);
  return card(t).child(cardHead(t, "chart", b.title, div().text_size(11.5).text_color(t.dim).child(`${sum} this week`)))
    .child(v_flex().px(18).pt(16).pb(12).child(plot).child(axis));
}

// --- a sortable table --------------------------------------------------------------------------------

export function table(v, b, t, key) {
  const sort = b.sort || { key: null, desc: false };
  const rows = [...b.rows];
  if (sort.key) {
    rows.sort((x, y) => {
      const a = x[sort.key], c = y[sort.key];
      const o = typeof a === "number" ? a - c : String(a).localeCompare(String(c));
      return sort.desc ? -o : o;
    });
  }
  const widths = { initiative: 130, open: 82, hours: 64, state: 92 };
  const cell = (c, el) => (widths[c.key] ? el.w(widths[c.key]).flex_none() : el.flex_1().min_w(0));
  const head = TableRow.new(`${key}-head`, 1).flex().h(32).px(12).items_center().gap(8).bg(t.chrome)
    .border_b(1).border_color(t.border);
  b.columns.forEach((c, n) => {
    const on = sort.key === c.key;
    head.child(cell(c, TableHead.new(`${key}-h-${c.key}`, n + 1).flex().gap(4).items_center().cursor_pointer()
      .text_size(11.5).font_medium().text_color(on ? t.foreground : t.dim).hover((s) => s.text_color(t.foreground))
      .on_click((_e, cx) => {
        b.sort = { key: c.key, desc: on ? !sort.desc : Boolean(c.num) };
        cx.notify();
      })
      .child(c.label).when(on, (el) => el.child(sort.desc ? "↓" : "↑"))));
  });
  const body = TableBody.new().flex().flex_col();
  rows.forEach((r, n) => {
    const row = TableRow.new(`${key}-r-${r[b.columns[0].key]}`, n + 2).flex().h(36).px(12).gap(8).items_center()
      .text_size(12.5).hover((s) => s.bg(t.hover)).when(n < rows.length - 1, (el) => el.border_b(1).border_color(t.border));
    b.columns.forEach((c, m) => {
      const value = r[c.key];
      const inner = c.pill ? pill(t, value, t[stateColor(value)])
        : div().truncate().text_color(m === 0 ? t.foreground : t.muted).when(m === 0, (el) => el.font_medium()).child(String(value));
      row.child(cell(c, TableCell.new(`${key}-c-${n}-${c.key}`, m + 1).flex().items_center().min_w(0).child(inner)));
    });
    body.child(row);
  });
  return card(t).child(cardHead(t, "table", b.title, div().text_size(11.5).text_color(t.dim).child(`${b.rows.length} rows`)))
    .child(Table.new(key).accessibility_label(b.title).row_count(b.rows.length + 1).column_count(b.columns.length)
      .flex().flex_col().child(TableHeader.new().child(head)).child(body));
}

// --- files to download -------------------------------------------------------------------------------

export function file(v, b, t, key) {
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

// --- the team: who talks to whom on the hub ---------------------------------------------------------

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

export function trafficRow(t, m, key, when) {
  const name = (id) => TEAM.find((n) => n.id === id)?.label || id;
  const color = t[KIND_COLOR[m.kind]] || t.accent;
  return v_flex().id(key).gap(3).py(6)
    .child(h_flex().gap(6).items_center().text_size(11.5)
      .child(div().text_color(memberColor(m.from, t)).font_medium().child(name(m.from)))
      .child(div().text_color(t.dim).child("→"))
      .child(div().text_color(memberColor(m.to, t)).font_medium().child(name(m.to)))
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

export function decision(v, b, t, key) {
  const color = t[KIND_COLOR[b.kind]] || t.accent;
  const body = v_flex().p(14).gap(10)
    .child(h_flex().gap(6).child(pill(t, b.kind, color)).child(pill(t, b.initiative, t.dim)))
    .child(div().text_size(14).font_semibold().child(b.title))
    .child(div().text_size(12.5).line_height("19px").text_color(t.muted).child(b.about));
  if (b.answered) {
    body.child(h_flex().gap(7).items_center().pt(2).text_size(12.5)
      .child(div().text_color(t.ansi2).child(icon("check", 14)))
      .child(div().child(`You answered “${b.answered}”.`))
      .child(div().text_color(t.dim).child("Demo: nothing was sent.")));
  } else {
    const row = h_flex().gap(8).pt(2).flex_wrap();
    b.options.forEach((o, n) => row.child(button(t, `${key}-o-${n}`, o, null, (cx) => v.answer(b, o, cx), n === 0)));
    body.child(row);
  }
  return card(t).border_color(b.answered ? t.border : color).child(cardHead(t, "bell", "Needs you")).child(body);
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

export const BLOCKS = { chart, table, file, team, card: decision, shortcuts };
