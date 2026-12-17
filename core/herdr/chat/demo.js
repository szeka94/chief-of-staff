// The chat window's scripted source (props {source: "demo"}, what the demo tour opens): made-up
// initiatives, team traffic and canned replies, played in the same view as the live source. Nothing
// here is read from a manager, and nothing is sent anywhere. The tool names in the traces are cos's
// own hub tools (core/bin/cos-mcp.py), to show what a connected assistant's work could look like.

export const OWNER = "Ann";

// The team as the hub sees it: the owner, the manager, initiative managers and their workers.
// x and y place each one in the team drawing, as shares of its box.
export const TEAM = [
  { id: "owner", label: OWNER, role: "owner", x: 0.5, y: 0.1 },
  { id: "manager", label: "manager", role: "manager", x: 0.5, y: 0.38 },
  { id: "shop", label: "shop", role: "initiative manager", initiative: "shop", x: 0.17, y: 0.66 },
  { id: "blog", label: "blog", role: "initiative manager", initiative: "blog", x: 0.5, y: 0.66 },
  { id: "acme", label: "acme", role: "initiative manager", initiative: "acme", x: 0.83, y: 0.66 },
  { id: "shop-w", label: "checkout-fix", role: "worker", initiative: "shop", x: 0.17, y: 0.92 },
  { id: "blog-w", label: "drafts", role: "worker", initiative: "blog", x: 0.5, y: 0.92 },
];

// The made-up initiatives have no Herdr space to take a colour from: these stand in for one (a real
// initiative's space colour wins). Distinct, so the demo's three never share a colour.
export const DEMO_COLORS = { shop: "ansi2", blog: "ansi4", acme: "ansi3" };

// Messages that reach the owner from the team, one at a time, in the order they arrive.
export const INBOX = [
  { agent: "shop", initiative: "shop", role: "initiative manager", kind: "review",
    text: "The checkout fix is ready for your review: tests pass, three files changed." },
  { agent: "drafts", initiative: "blog", role: "worker", kind: "report",
    text: "First draft of the launch post is done: about 900 words, following the outline." },
  { agent: "acme", initiative: "acme", role: "initiative manager", kind: "question",
    text: "The invoice is due Friday. Send it as usual, or hold it until the call?" },
  { agent: "checkout-fix", initiative: "shop", role: "worker", kind: "report",
    text: "Two new tests cover the retry path. The pull request is open." },
  { agent: "blog", initiative: "blog", role: "initiative manager", kind: "fyi",
    text: "I'll read the draft before it reaches you; expect it this afternoon." },
];

export const LINKS = [
  ["owner", "manager"], ["manager", "shop"], ["manager", "blog"], ["manager", "acme"],
  ["shop", "shop-w"], ["blog", "blog-w"],
];

// Hub traffic the team panel plays, one after another, round and round.
export const TRAFFIC = [
  { from: "shop-w", to: "shop", kind: "report", title: "Checkout fix: tests pass, PR open" },
  { from: "shop", to: "manager", kind: "review", title: "Review the checkout fix" },
  { from: "manager", to: "owner", kind: "review", title: "Raised: review the checkout fix" },
  { from: "manager", to: "blog", kind: "task", title: "Draft the launch post" },
  { from: "blog", to: "blog-w", kind: "task", title: "Outline, then a first draft" },
  { from: "acme", to: "manager", kind: "question", title: "Invoice due Friday: send it?" },
  { from: "blog-w", to: "blog", kind: "report", title: "First draft ready" },
  { from: "manager", to: "acme", kind: "answer", title: "Yes, send it Friday" },
];

export const KIND_COLOR = { report: "ansi4", review: "ansi5", task: "ansi2", question: "ansi3", answer: "ansi6",
  decision: "accent", approve: "ansi2", error: "blocked" };

export const COMMANDS = [
  { cmd: "/chart", about: "hours this week, and the hub's traffic, as charts" },
  { cmd: "/table", about: "every initiative's status, as a sortable table" },
  { cmd: "/team", about: "who talks to whom on the hub" },
  { cmd: "/file", about: "a report to download" },
  { cmd: "/decide", about: "an Attention item to answer in the chat" },
  { cmd: "/inbox", about: "messages arriving from initiative managers and workers" },
  { cmd: "/keys", about: "the keyboard shortcuts" },
  { cmd: "/demo", about: "all of the above in one reply" },
];

export const SUGGESTIONS = [
  { label: "Hours this week", text: "/chart" },
  { label: "How is every initiative doing?", text: "/table" },
  { label: "Who is talking to whom?", text: "/team" },
  { label: "Something needs me?", text: "/decide" },
  { label: "Messages from the team", text: "/inbox" },
  { label: "Export a weekly report", text: "/file" },
  { label: "Show me everything", text: "/demo" },
];

export const SHORTCUTS = [
  ["Enter", "send"],
  ["Esc", "stop the reply, or leave voice mode"],
  ["Ctrl + I", "voice mode (a demo)"],
  ["Alt + T", "the team panel"],
  ["Ctrl + E", "open or fold every thinking trace"],
  ["Ctrl + L", "a new conversation"],
  ["Ctrl + /", "these shortcuts"],
  ["/", "commands: type it in the box"],
];

const HOURS = [
  { label: "shop", value: 12.5 },
  { label: "acme", value: 9.5 },
  { label: "blog", value: 6 },
  { label: "chief-of-staff", value: 4 },
];

const TRAFFIC_WEEK = [["Mon", 14], ["Tue", 22], ["Wed", 18], ["Thu", 31], ["Fri", 26], ["Sat", 7], ["Sun", 11]]
  .map(([label, value]) => ({ label, value }));

const STATUS = {
  columns: [
    { key: "initiative", label: "Initiative" },
    { key: "open", label: "Open items", num: true },
    { key: "hours", label: "Hours", num: true },
    { key: "last", label: "Last message" },
    { key: "state", label: "State", pill: true },
  ],
  rows: [
    { initiative: "shop", open: 2, hours: 12.5, last: "Review the checkout fix", state: "needs you" },
    { initiative: "blog", open: 1, hours: 6, last: "First draft ready", state: "working" },
    { initiative: "acme", open: 1, hours: 9.5, last: "Invoice due Friday", state: "waiting" },
    { initiative: "chief-of-staff", open: 0, hours: 4, last: "The chat window is live", state: "idle" },
  ],
};

const STATE_COLOR = { "needs you": "blocked", working: "ansi2", waiting: "ansi3", idle: "dim" };
export function stateColor(state) { return STATE_COLOR[state] || "dim"; }

function csv(table) {
  const cell = (v) => (/[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
  return [table.columns.map((c) => cell(c.label)).join(","),
    ...table.rows.map((r) => table.columns.map((c) => cell(r[c.key])).join(","))].join("\n") + "\n";
}

function report() {
  return [`# Weekly report (demo)`, "", `For ${OWNER}. Made up by the chat preview: no manager was asked.`, "",
    "## Hours", ...HOURS.map((h) => `- ${h.label}: ${h.value} h`), "",
    "## Initiatives", ...STATUS.rows.map((r) => `- **${r.initiative}**: ${r.state}, ${r.open} open, last "${r.last}"`),
    ""].join("\n");
}

// Each reply: the steps its trace shows while it works (think: a thought; tool: a cos tool call), then
// the blocks it answers with.
const think = (text, ms = 500) => ({ kind: "think", text, ms });
const tool = (name, args, result, ms = 600) => ({ kind: "tool", name, args, result, ms });

const REPLIES = {
  chart: () => ({
    steps: [
      think("Hours by initiative are in the hours files; the hub's traffic is in its spool."),
      tool("cos.status", "{}", "4 initiatives; hours this week: shop 12.5, acme 9.5, blog 6, chief-of-staff 4"),
      tool("cos.read_messages", '{"limit": 200}', "129 messages across the week"),
    ],
    blocks: [
      { type: "md", text: "**32 hours** this week so far. shop took the most, mostly the checkout fix." },
      { type: "chart", kind: "bars", title: "Hours this week", unit: "h", data: HOURS },
      { type: "chart", kind: "line", title: "Hub messages per day", unit: "messages", data: TRAFFIC_WEEK },
    ],
  }),
  table: () => ({
    steps: [
      tool("cos.list_agents", "{}", "manager, shop, blog, acme running; 2 workers"),
      tool("cos.attention", "{}", "4 open items: shop 2, blog 1, acme 1"),
      think("Sort by what needs Ann first."),
    ],
    blocks: [
      { type: "md", text: "One initiative **needs you**: shop has a review waiting. Click a column to sort." },
      { type: "table", title: "Initiatives", ...STATUS },
    ],
  }),
  team: () => ({
    steps: [
      tool("cos.list_agents", "{}", "7 on the hub: owner, manager, 3 initiative managers, 2 workers"),
      tool("cos.read_messages", '{"limit": 20}', "8 messages in the last day"),
      think("Draw it as a tree: the owner talks only to the manager, workers only to their initiative manager."),
    ],
    blocks: [
      { type: "md", text: "Everything goes through the hub. **Alt T** opens the team panel, where the traffic plays live." },
      { type: "team" },
    ],
  }),
  file: () => ({
    steps: [
      tool("cos.status", "{}", "4 initiatives"),
      think("A CSV for the spreadsheet, and the same week as a short report."),
    ],
    blocks: [
      { type: "md", text: "Two files. **Save** asks where; nothing is written until you pick a folder." },
      { type: "file", name: "initiatives.csv", mime: "CSV", content: csv(STATUS) },
      { type: "file", name: "weekly-report.md", mime: "Markdown", content: report() },
    ],
  }),
  decide: () => ({
    steps: [
      tool("cos.attention", "{}", "1 item needs a decision: shop, review"),
      tool("cos.read_agent", '{"id": "shop"}', "the fix changes 3 files; tests pass"),
    ],
    blocks: [
      { type: "md", text: "One thing needs you. Answer it here, and it goes back to shop through the manager." },
      { type: "card", kind: "review", initiative: "shop", title: "Merge the checkout fix?",
        about: "The fix stops the double charge on retry. Tests pass; the change is three files.",
        options: ["Merge it", "Ask for changes", "Discuss"] },
    ],
  }),
  keys: () => ({ steps: [], blocks: [{ type: "shortcuts" }] }),
  inbox: () => ({
    steps: [tool("cos.read_messages", '{"limit": 10}', "3 new: shop, blog, acme")],
    blocks: [{ type: "md", text: "Three new messages from the team. They arrive below, each in its initiative's colour." }],
    then: { inbox: 3 },
  }),
};

const GENERAL = [
  "This is a demo reply: no assistant is connected yet. Try one of the commands, or type **/** to see them.",
  "Still a demo. A connected assistant would answer here, and its thinking above would show the cos tools it used.",
];

export function replyFor(text, turn) {
  const t = text.trim().toLowerCase();
  const cmd = t.startsWith("/") ? t.slice(1).split(/\s+/)[0] : "";
  const to = /^@([\w-]+)/.exec(t)?.[1];
  if (to) {
    return {
      steps: [tool("cos.send", `{"to": "${to}", "kind": "answer"}`, `delivered to ${to} (demo: nothing was sent)`, 700)],
      blocks: [{ type: "md", text: `Sent to **${to}**. Its answer will arrive here, like the other messages from the team.` }],
    };
  }
  if (cmd === "demo") {
    const parts = ["chart", "table", "team", "decide", "file"].map((k) => REPLIES[k]());
    return { steps: parts.flatMap((p) => p.steps).slice(0, 7), blocks: parts.flatMap((p) => p.blocks) };
  }
  if (cmd === "help") return REPLIES.keys();
  if (REPLIES[cmd]) return REPLIES[cmd]();
  const words = [["chart", /hour|chart|graph|week/], ["table", /status|table|initiative/],
    ["team", /team|who|talk|agent/], ["file", /export|download|csv|report|file/],
    ["decide", /decide|approve|review|attention|need/], ["keys", /shortcut|key/], ["inbox", /inbox|message|new|unread/]];
  const hit = words.find(([, re]) => re.test(t));
  if (hit) return REPLIES[hit[0]]();
  return {
    steps: [think("Nothing to look up for this one."), tool("cos.list_agents", "{}", "manager, shop, blog, acme")],
    blocks: [{ type: "md", text: GENERAL[turn % GENERAL.length] }],
  };
}

export const VOICE_LINE = "How is every initiative doing this week?";

// --- the scripted source: what the view asks of a source, played from the replies above -----------

const TICK_MS = 3500;           // the team panel plays a message this often
const ARRIVE_MS = 20000;        // a message from the team arrives this often, on its own…
const ARRIVE_MAX = 4;           // …this many times in a session, so the demo doesn't nag

// One conversation, held in memory and gone when the window closes. `view` is the chat view: its
// input, whether the team panel is open, whether the window is shown, and keeping the newest in view.
export class Scripted {
  constructor(view) {
    this.view = view;
    this.demo = true;
    this.problem = null;        // the live source's "can't connect"; the demo always can
    this.placeholder = "Message the assistant, or type / for commands";
    this.messages = [];         // {id, from: "you", text, at}, {id, from: "reply", at, status, trace, blocks, text}
                                // or {id, from: "agent", agent, initiative, role, kind, text, at, fresh}
    this.next = 1;              // message ids
    this.turn = 0;
    this.run = 0;               // the reply being written; a new one, Stop or Clear makes the old one's timers moot
    this.voice = null;          // {heard, run}: voice mode is on
    this.flow = null;           // the hub message the team panel shows on its way
    this.feed = [];             // what the team panel has played, newest first
    this.played = 0;
    this.arrived = 0;           // messages from the team so far (the next one is INBOX[arrived])
    this.unprompted = 0;        // of those, how many came on their own
  }

  start(cx) {
    cx.timer.every(TICK_MS, (cx) => {
      if (!this.view.panel || !this.view.visible()) return;
      this.play(cx);
    });
    const unprompted = (cx) => {
      if (this.unprompted >= ARRIVE_MAX || this.working() || this.voice || !this.view.visible()) return;
      this.unprompted++;
      this.arrive(cx);
    };
    cx.timer.after(8000, unprompted);
    cx.timer.every(ARRIVE_MS, unprompted);
  }

  title() { return "Assistant"; }
  subtitle() { return "Preview · demo replies, not connected"; }
  threads() { return []; }
  rows() { return this.messages; }
  cards() { return []; }
  banner() { return null; }
  item() { return null; }
  hint() { return null; }
  loaded() { return true; }
  canSend() { return !this.working(); }

  // The demo's own commands, in the composer's list as the live source gives an agent's.
  slashList() { return COMMANDS.map((c) => ({ name: c.cmd, about: c.about, kind: "command" })); }

  // A message from the team: who sent it, in the demo's words.
  describe(m) {
    return { name: m.agent, initiative: m.initiative,
      role: m.role === "worker" ? `worker in ${m.initiative}` : "initiative manager" };
  }

  working() {
    return this.messages.find((m) => m.status === "working") || null;
  }

  submit(raw, cx) {
    const text = raw.trim();
    if (!text || this.working()) return;
    this.view.input.set_value("");
    this.messages.push({ id: this.next++, from: "you", text, at: Date.now() });
    this.reply(replyFor(text, this.turn++), cx);
    this.view.input.focus();
  }

  // Play a scripted reply: its steps appear one by one in the trace, then its blocks.
  reply(script, cx) {
    const run = ++this.run;
    const m = { id: this.next++, from: "reply", at: Date.now(), status: "working", blocks: [], text: "",
      trace: { steps: script.steps.map((s) => ({ ...s })), shown: 0, started: Date.now(), ended: 0, open: false } };
    this.messages.push(m);
    const step = (n, cx) => {
      if (this.run !== run || m.status !== "working") return;
      if (n > 0) m.trace.steps[n - 1].done = true;
      if (n < m.trace.steps.length) {
        m.trace.shown = n + 1;
        cx.timer.after(m.trace.steps[n].ms, (cx) => step(n + 1, cx));
      } else {
        cx.timer.after(350, (cx) => {
          if (this.run !== run) return;
          m.status = "done";
          m.blocks = script.blocks;
          for (let n = 0; n < (script.then?.inbox || 0); n++) {
            cx.timer.after(900 + n * 1300, (cx) => { if (this.run === run) this.arrive(cx); });
          }
          m.text = m.blocks.filter((b) => b.type === "md").map((b) => b.text).join("\n\n");   // what Copy copies
          m.trace.ended = Date.now();
          m.at = Date.now();
          this.view.follow();
          cx.notify();
        });
      }
      this.view.follow();
      cx.notify();
    };
    cx.timer.after(250, (cx) => step(0, cx));
    this.view.follow(true);     // the owner's own message: to the end
    cx.notify();
  }

  // A message from an initiative manager or a worker reaches the owner.
  arrive(cx) {
    const m = INBOX[this.arrived++ % INBOX.length];
    const msg = { ...m, id: this.next++, from: "agent", at: Date.now(), fresh: true };
    this.messages.push(msg);
    cx.timer.after(2500, (cx) => { msg.fresh = false; cx.notify(); });
    this.view.follow();
    cx.notify();
  }

  stop(cx) {
    const m = this.working();
    if (!m) return;
    this.run++;
    m.status = "stopped";
    m.trace.ended = Date.now();
    m.blocks = [];
    cx.notify();
  }

  clear(cx) {
    this.run++;
    this.messages = [];
    this.turn = 0;
    if (this.voice) this.endVoice(false, cx);
    this.view.input.focus();
    cx.notify();
  }

  answer(b, option, cx) {
    if (this.working()) return;
    b.answered = option;
    b.result = "Demo: nothing was sent.";
    this.reply({
      steps: [{ kind: "tool", name: "cos.answer", args: `{"id": "shop-12", "choice": "${option}"}`,
        result: "recorded; the manager relays it to shop (demo: nothing was sent)", ms: 700 }],
      blocks: [{ type: "md", text: `Done. shop will hear **“${option}”** through the manager, and the item leaves your Attention list.` }],
    }, cx);
  }

  // --- voice mode: a demo; nothing listens and nothing is recorded ---------------------------------

  startVoice(cx) {
    if (this.working()) return;
    const run = ++this.run;
    this.voice = { heard: "", run };
    const words = VOICE_LINE.split(" ");
    const say = (n, cx) => {
      if (this.voice?.run !== run) return;
      if (n < words.length) {
        this.voice.heard = words.slice(0, n + 1).join(" ");
        cx.timer.after(170, (cx) => say(n + 1, cx));
      } else {
        cx.timer.after(800, (cx) => { if (this.voice?.run === run) this.endVoice(true, cx); });
      }
      cx.notify();
    };
    cx.timer.after(1300, (cx) => say(0, cx));
    cx.notify();
  }

  endVoice(send, cx) {
    const heard = this.voice?.heard || "";
    this.voice = null;
    this.run++;
    if (send && heard) this.submit(heard, cx);
    cx.notify();
  }

  // --- the team panel: the next hub message shows at its sender, then slides to its receiver -------

  play(cx) {
    const m = TRAFFIC[this.played % TRAFFIC.length];
    this.flow = { ...m, n: this.played++, arrived: false };
    this.feed.unshift({ ...m, at: Date.now(), n: this.flow.n });
    this.feed.length = Math.min(this.feed.length, 12);
    cx.timer.after(60, (cx) => { if (this.flow) { this.flow.arrived = true; cx.notify(); } });
    cx.notify();
  }
}
