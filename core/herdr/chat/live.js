// The chat window's live source: the owner's threads with the manager and each initiative manager,
// read from their own sessions through the chat CLI (core/bin/chat.py, docs/design/chat.md).
//
// The home is the one Herdr's cos-home file names (written by `chat.py install-mod` and the
// Attention mod's install). Every read and write goes through the CLI there, with --home:
//   version --json                      {version, enabled}: the window speaks VERSION
//   threads --json                      the thread list and the team on the hub
//   read <thread> --json [--after C]    the thread's events since cursor C, and its open items
//   traffic --json [--after S]          the hub's message log
//   say <thread> --text=T --json        the owner's message, typed into that thread's terminal
// and the Attention CLI (core/bin/attention.py) for the inbox and for answering a card. Two secrets
// in Herdr's home show the CLI it is the owner's window (core/lib/chat/owner.py): the read token goes
// with read and traffic, which run all the time, on the CLI's stdin and never on a command line; the
// panel's token (attention.py TOKEN) goes as an argument only with say and answer, when the owner clicks.
//
// It never falls back to made-up data: no home, a CLI of another release, or chat switched off is
// one plain sentence in the window. Nothing is retried on its own: a refused message stays in the
// box with the reason.
import { exec, appHome, readTextFile, watchFolder, run, checking, spaces } from "herdr";

export const VERSION = 1;          // what this window needs of chat.py `version`, raised together
const POLL_MS = 5000;              // the shown thread is read this often while nothing watches it
const SLOW_TICKS = 6;              // …and every this many ticks even then; threads, inbox and traffic too
const LIMIT = 200;                 // events per read
const MAX_ROWS = 400;              // rows kept per thread: older ones leave the top
const TRAFFIC_KEEP = 50;
const BODY_MAX = 4000;             // a hub message's body shown, at most
const WATCH_PAUSE_MS = 1000;       // after a watched folder changes, this long before reading again
const READ_TOKEN = "cos-chat-read-token";   // chat/owner.py READ_FILE, made by chat.py install-mod
const CHAT_TAB = "chat";                     // a thread's chat tab in its space (core/lib/chat/dock.py TAB)
const STDIN_FROM = 'exec "$@" < "$0"';      // sh -c STDIN_FROM <file> <program> <args…>: the file is its stdin

function plain(message) {
  return Object.assign(new Error(message), { plain: true });
}

function why(e) {
  return String(e?.message ?? e);
}

function stamp(at) {
  const ms = Date.parse(at || "");
  return Number.isNaN(ms) ? 0 : ms;
}

async function chatHome() {
  const pointer = await readTextFile(`${appHome()}/cos-home`);
  if (pointer === null) return null;
  const home = pointer.replace(/\r?\n$/, "");
  if (!home.startsWith("/") || /[\r\n\0]/.test(home)) throw plain("Herdr's cos-home file must name one absolute folder.");
  return home;
}

// A thread's events (core/bin/chat.py read) as the rows the view draws, added as they come: an owner
// turn, a reply (the agent's text, its tool calls as a trace, its `show` blocks, until the next
// row of another kind), a hub message in or out, a notice. Rows are kept, so what was opened or
// sorted in them stays as more arrive.
class Timeline {
  constructor() {
    this.rows = [];
    this.turn = null;           // the reply being added to
    this.calls = new Map();     // call id → what it drew ({step}, {out}, or {turn, blocks}), until its result comes
  }

  add(events) {
    for (const e of events) this.one(e);
    if (this.rows.length > MAX_ROWS) this.rows.splice(0, this.rows.length - MAX_ROWS);
  }

  push(row) {
    this.turn = null;
    this.rows.push(row);
  }

  reply(e) {
    const at = stamp(e.at);
    if (!this.turn) {
      this.turn = { id: `e-${e.id}`, from: "reply", at, status: "done", blocks: [], text: "",
        trace: { steps: [], shown: 0, started: 0, ended: 0, open: false } };
      this.rows.push(this.turn);
    }
    if (at) this.turn.at = at;
    return this.turn;
  }

  one(e) {
    if (!e || typeof e !== "object") return;
    const id = `e-${e.id}`, at = stamp(e.at);
    if (e.type === "owner") this.push({ id, from: "you", text: String(e.text ?? ""), at });
    else if (e.type === "assistant") {
      const m = this.reply(e);
      m.blocks.push({ type: "md", text: String(e.text ?? "") });
      m.text = m.text ? `${m.text}\n\n${e.text}` : String(e.text ?? "");
    } else if (e.type === "step") {
      const tr = this.reply(e).trace;
      const step = { kind: "tool", name: String(e.tool ?? ""), args: String(e.summary ?? ""), result: "", status: "", done: false };
      tr.steps.push(step);
      tr.shown = tr.steps.length;
      this.calls.set(e.call, { step });
    } else if (e.type === "step_result") {
      this.result(e);
    } else if (e.type === "blocks") {
      if (!Array.isArray(e.blocks)) return;
      const turn = this.reply(e);
      turn.blocks.push(...e.blocks);
      this.calls.set(e.call, { turn, blocks: e.blocks });
    } else if (e.type === "hub_in") {
      const body = typeof e.body === "string" ? e.body.slice(0, BODY_MAX) : "";
      this.push({ id, from: "agent", agent: String(e.from ?? ""), kind: String(e.kind ?? ""), title: String(e.title ?? ""),
        text: body ? `${e.title}\n\n${body}` : String(e.title ?? ""), at });
    } else if (e.type === "hub_out") {
      const out = { id, from: "out", to: String(e.to ?? ""), kind: String(e.kind ?? ""), title: String(e.title ?? ""), at,
        failed: "" };
      this.push(out);
      this.calls.set(e.call, { out });
    } else if (e.type === "notice") {
      this.push({ id, from: "notice", text: String(e.text ?? ""), at });
    }
    // Another type is from a newer CLI: the version check says so; it isn't drawn.
  }

  // How a call ended. A `send` or `show` the hub refused was never delivered: its row says "not
  // sent", and the blocks it would have shown leave the reply for a failed step in its trace.
  result(e) {
    const drawn = this.calls.get(e.call);
    if (!drawn) return;
    this.calls.delete(e.call);
    const reason = e.why ? `: ${e.why}` : "";
    const ended = e.status === "ok" ? "done" : e.status === "denied" ? `denied${reason}` : `failed${reason}`;
    if (drawn.step) {
      Object.assign(drawn.step, { done: true, status: e.status, result: ended });
    } else if (drawn.out && e.status !== "ok") {
      drawn.out.failed = `not sent: ${e.status === "denied" ? "denied" : "the hub refused it"}${reason}`;
    } else if (drawn.turn && e.status !== "ok") {
      const turn = drawn.turn;
      turn.blocks = turn.blocks.filter((b) => !drawn.blocks.includes(b));
      turn.trace.steps.push({ kind: "tool", name: "show", args: "", result: `not shown, ${ended}`, status: e.status,
        done: true });
      turn.trace.shown = turn.trace.steps.length;
    }
  }
}

// What a CLI printed: its JSON record, or an Error with the reason it gave.
function parsed(r) {
  let out = null;
  try { out = JSON.parse(r.stdout); } catch { /* not JSON: the reason is on stderr */ }
  if (r.code !== 0 || !out || typeof out !== "object") {
    throw new Error(out?.error || out?.reason || r.stderr.trim().split("\n").pop() || `exit ${r.code}`);
  }
  return out;
}

export class Live {
  constructor(view) {
    this.view = view;
    this.demo = false;
    this.problem = null;        // the one sentence shown instead of the chat
    this.connecting = true;
    this.placeholder = "Message this thread's agent";
    this.home = null;
    this.list = [];             // threads, from `threads`
    this.team = [];
    this.selected = null;       // a thread id
    this.reads = {};            // thread id → what was read of it
    this.cardsById = {};        // item id → the card drawn for it (what was clicked stays on it)
    this.inbox = null;          // the open Attention items, from attention.py list
    this.inboxError = null;
    this.queue = { watching: null };   // the Attention queue's folder, while it is watched
    this.traffic = null;        // newest first
    this.trafficCursor = null;
    this.trafficReason = "";
    this.note = null;           // the composer's {text, error}: a refused message's reason
    this.sending = false;
    this.ticks = 0;
  }

  start(cx) {
    if (checking()) return;
    cx.spawn((cx) => this.connect(cx));
    cx.timer.every(POLL_MS, (cx) => this.tick(cx));
  }

  async connect(cx) {
    try {
      this.home = await chatHome();
      if (!this.home) {
        throw plain("No chief-of-staff home is linked to this Herdr: run core/bin/chat.py install-mod in your manager home.");
      }
      const v = await this.chat(["version", "--json"]);
      if (v.version !== VERSION) {
        throw plain(`This window and ${this.home} are different releases (window v${VERSION}, CLI v${v.version}): `
          + `pull ${this.home}, then reload the mod.`);
      }
      if (v.enabled !== true) throw plain(`Chat is off in ${this.home}: set [chat] enabled = true in its manager.toml.`);
      await this.loadThreads();
      this.loadInbox(cx);
      if (this.selected) this.read(this.selected, cx);
    } catch (e) {
      this.problem = why(e);
    } finally {
      this.connecting = false;
      cx.notify();
    }
  }

  // Each tick, while the window shows: the thread shown, unless its folder is watched; every
  // SLOW_TICKS, everything.
  tick(cx) {
    if (this.problem || this.connecting || !this.view.visible()) return;
    const slow = ++this.ticks % SLOW_TICKS === 0;
    const shown = this.reads[this.selected];
    if (this.selected && (slow || !shown?.watching)) this.read(this.selected, cx);
    if (!slow) return;
    cx.spawn(async (cx) => {
      try { await this.loadThreads(); } catch (e) { if (e.plain) this.problem = e.message; }   // else: the list as it was
      cx.notify();
    });
    if (!this.queue.watching) this.loadInbox(cx);
    if (this.view.panel) this.loadTraffic(cx);
  }

  // --- the CLIs ------------------------------------------------------------------------------------

  async call(cli, args) {
    return parsed(await exec("python3", [cli, ...args], { timeout: 60000 }));
  }

  chat(args) {
    return this.call(`${this.home}/core/bin/chat.py`, ["--home", this.home, ...args]);
  }

  attention(args) {
    return this.call(`${this.home}/core/bin/attention.py`, args);
  }

  // The panel's token, as the Attention mod reads it; `attention.py token` makes it when missing.
  // "" without one: the CLI then answers with less, or refuses, and says so.
  async token() {
    const path = `${appHome()}/cos-panel-token`;
    let text = await readTextFile(path);
    if (text === null) {
      try { await this.attention(["token"]); } catch { /* the call that needs it says what is missing */ }
      text = await readTextFile(path);
    }
    return (text || "").trim();
  }

  async withToken(args) {
    const token = await this.token();
    return token ? [...args, `--panel-token=${token}`] : args;
  }

  // read and traffic, with the read token (made by `chat.py install-mod`) on the CLI's stdin and
  // never on a command line, where every process of this user could see it all day: sh opens the
  // token's file ("$0") as the stdin of the CLI ("$@"). Nothing of ours is put into the script.
  // Without the file the CLI gives the thread's state only, and the window says to run install-mod.
  async reading(args) {
    const file = `${appHome()}/${READ_TOKEN}`;
    if (!((await readTextFile(file)) || "").trim()) return this.chat(args);
    const cli = ["python3", `${this.home}/core/bin/chat.py`, "--home", this.home, ...args, "--read-token-stdin"];
    return parsed(await exec("sh", ["-c", STDIN_FROM, file, ...cli], { timeout: 60000 }));
  }

  // --- reading -------------------------------------------------------------------------------------

  async loadThreads() {
    const out = await this.chat(["threads", "--json"]);
    if (out.enabled === false) throw plain(`Chat is off in ${this.home}: set [chat] enabled = true in its manager.toml.`);
    this.list = Array.isArray(out.threads) ? out.threads : [];
    this.team = Array.isArray(out.team) ? out.team : [];
    const pinned = this.view.pinned;
    if (pinned) {
      if (!this.list.some((th) => th.id === pinned)) throw plain(`${this.home} has no thread ${pinned}: close this tab.`);
      this.selected = pinned;
    } else if (!this.list.some((th) => th.id === this.selected)) {
      let last = null;
      try { last = localStorage.getItem("chat.thread"); } catch { /* not remembered */ }
      this.selected = (this.list.find((th) => th.id === last) || this.list[0])?.id ?? null;
    }
  }

  readOf(id) {
    this.reads[id] ??= { timeline: new Timeline(), cursor: "", state: "", detail: "", attention: [], error: null,
      loaded: false, reading: false, again: false, watching: null };
    return this.reads[id];
  }

  // The thread's new events, from where the last read ended (all of them again after a reset).
  read(id, cx) {
    const r = this.readOf(id);
    if (r.reading) { r.again = true; return; }
    r.reading = true;
    cx.spawn(async (cx) => {
      try {
        const args = ["read", id, "--json", "--limit", String(LIMIT)];
        if (r.cursor) args.push("--after", r.cursor);
        const out = await this.reading(args);
        if (out.reset) r.timeline = new Timeline();
        r.timeline.add(Array.isArray(out.events) ? out.events : []);
        r.cursor = typeof out.cursor === "string" ? out.cursor : "";
        r.state = out.state;
        r.detail = out.detail;
        r.attention = Array.isArray(out.attention) ? out.attention : [];
        r.error = null;
        r.loaded = true;
        if (typeof out.folder === "string" && out.folder.startsWith("/")) {
          // The session record's folder: read again on a change while the thread is the one shown.
          this.watch(r, out.folder, (cx) => { if (id === this.selected && this.view.visible()) this.read(id, cx); }, cx);
        }
        if (id === this.selected && out.events?.length) this.view.follow();
      } catch (e) {
        r.error = `This thread can't be read: ${why(e)}`;
      } finally {
        r.reading = false;
        cx.notify();
        if (r.again) { r.again = false; this.read(id, cx); }
      }
    });
  }

  // Read again when something under `folder` changes, after a pause that gathers a burst of writes
  // into one read; the timer reads anyway if the watch fails.
  watch(holder, folder, reload, cx) {
    if (holder.watching === folder) return;
    holder.watching = folder;
    cx.spawn(async (cx) => {
      while (holder.watching === folder) {
        try { await watchFolder(folder); } catch { holder.watching = null; return; }
        await new Promise((resolve) => cx.timer.after(WATCH_PAUSE_MS, resolve));
        if (holder.watching === folder) reload(cx);
      }
    });
  }

  loadInbox(cx) {
    cx.spawn(async (cx) => {
      try {
        const out = await this.attention(["list", "--json"]);
        this.inbox = Array.isArray(out.items) ? out.items : [];
        this.inboxError = null;
        if (typeof out.queue === "string" && out.queue.startsWith("/")) {
          this.watch(this.queue, out.queue, (cx) => { this.loadInbox(cx); if (this.selected) this.read(this.selected, cx); }, cx);
        }
      } catch (e) {
        this.inboxError = `The Attention list can't be read: ${why(e)}`;
      }
      cx.notify();
    });
  }

  loadTraffic(cx) {
    cx.spawn(async (cx) => {
      try {
        const args = ["traffic", "--json"];
        if (this.trafficCursor !== null) args.push("--after", String(this.trafficCursor));
        const out = await this.reading(args);
        if (!out.available) {
          this.traffic = null;
          this.trafficReason = out.reason || "The hub's traffic isn't available.";
        } else {
          const fresh = Array.isArray(out.messages) ? [...out.messages].reverse() : [];
          this.traffic = [...fresh, ...(this.traffic || [])].slice(0, TRAFFIC_KEEP);
          this.trafficCursor = out.cursor ?? this.trafficCursor;
          this.trafficReason = "";
        }
      } catch (e) {
        this.trafficReason = `The hub's traffic can't be read: ${why(e)}`;
      }
      cx.notify();
    });
  }

  // --- what the view draws -------------------------------------------------------------------------

  thread() {
    return this.list.find((th) => th.id === this.selected) || null;
  }

  title() {
    return this.thread()?.title || "Chat";
  }

  subtitle() {
    const th = this.thread();
    if (!th) return this.home || "";
    return th.running ? (th.status || "running") : "not running";
  }

  threads() {
    return this.list;
  }

  select(id, cx) {
    const th = this.list.find((x) => x.id === id);
    if (!th) return;
    if (this.view.pinned) {
      // Docked, the tab shows its own thread: another one is shown in its own space's chat tab,
      // else in its agent's tab.
      if (id === this.selected) return;
      const space = spaces().find((sp) => sp.name === th.space);
      const tab = space?.tabs?.find((tb) => tb.name === CHAT_TAB)?.id || th.tab_id;
      if (tab) run("tab.select", { id: tab });
      return;
    }
    this.selected = id;
    this.note = null;
    try { localStorage.setItem("chat.thread", id); } catch { /* not remembered */ }
    this.read(id, cx);
    this.view.follow();
  }

  rows() {
    const r = this.reads[this.selected];
    if (!r) return [];
    const rows = r.timeline.rows;
    // The last reply of a working agent, with a call still out, is the one being written.
    const last = rows[rows.length - 1];
    if (last?.from === "reply") {
      const busy = this.thread()?.status === "working" && last.trace.steps.some((s) => !s.done);
      last.status = busy ? "working" : "done";
    }
    return rows;
  }

  loaded() {
    return Boolean(this.reads[this.selected]?.loaded);
  }

  // The card for an Attention item, kept across reads so what was clicked on it stays.
  // A permission prompt (relayed, or a pi request) or an item that runs a command is never answered
  // here: the card doesn't show the call it would approve, the Attention panel does.
  cardOf(item) {
    const card = this.cardsById[item.id] ??= {};
    Object.assign(card, item);
    const questions = Array.isArray(item.questions) ? item.questions.length : 0;
    card.elsewhere = item.relay || item.policy_request
      ? "It is a permission prompt: answer it in the Attention panel, where the call is shown."
      : item.action ? "It runs a command when approved: answer it in the Attention panel, where the command is shown."
        : item.panel_only ? "It approves a call: answer it in the Attention panel, where the call is shown."
        : questions ? `It asks ${questions} question${questions === 1 ? "" : "s"}: answer it in the Attention panel.`
          : !item.options?.length ? "It needs a written answer: answer it in the Attention panel." : "";
    return card;
  }

  cards() {
    return (this.reads[this.selected]?.attention || []).map((item) => this.cardOf(item));
  }

  item(id) {
    const found = (this.reads[this.selected]?.attention || []).find((i) => i.id === id)
      || (this.inbox || []).find((i) => i.id === id);
    return found ? this.cardOf(found) : null;
  }

  // What the owner must be able to read about the thread shown, first things first.
  banner() {
    const th = this.thread(), r = this.reads[this.selected];
    if (!th) return null;
    if (r?.error) return { text: r.error, error: true };
    if (!th.running || r?.state === "stopped") return { text: "Not running: start it from its space." };
    if (th.status === "blocked") {
      return { text: "Waiting on a prompt in its terminal.", button: th.tab_id ? { id: "chat-open-terminal", label: "Open terminal",
        click: () => run("tab.select", { id: th.tab_id }) } : undefined };
    }
    if (r?.state === "no-transcript") return { text: "Running, but its conversation can't be read: no transcript was found." };
    if (r?.detail === "none") {
      return { text: "The conversation is hidden: the window's read token is missing. Run core/bin/chat.py install-mod in your manager home." };
    }
    return null;
  }

  // Open terminal, docked: select the agent's own tab. Null while it has none.
  terminal() {
    const th = this.thread();
    return this.view.pinned && th?.running && th.tab_id ? () => run("tab.select", { id: th.tab_id }) : null;
  }

  hint() {
    const th = this.thread();
    return th ? `Enter sends to ${th.title}: typed into its terminal as your message` : null;
  }

  canSend() {
    return Boolean(this.thread()?.running) && !this.sending;
  }

  // Who an agent id on the hub is, from the directory: {name, initiative, role} in plain words.
  describe(m) {
    const a = this.team.find((x) => x.id === m.agent);
    if (!a) return { name: m.agent || "?", initiative: "", role: "on the hub" };
    if (a.role === "manager") return { name: "manager", initiative: "", role: "the manager" };
    return { name: a.role === "initiative-manager" && a.initiative ? a.initiative : a.id, initiative: a.initiative || "",
      role: `${String(a.role || "agent").replace(/-/g, " ")}${a.initiative ? ` in ${a.initiative}` : ""}` };
  }

  // --- what the owner does -------------------------------------------------------------------------

  // The message, typed into the thread's terminal by the CLI (`say`): sent once, never retried; a
  // refusal keeps the draft and says why.
  submit(raw, cx) {
    const text = raw.trim();
    const th = this.thread();
    if (!text || !th || !this.canSend()) return;
    this.sending = true;
    this.note = { text: `Sending to ${th.title}…`, error: false };
    cx.spawn(async (cx) => {
      try {
        const out = await this.chat(await this.withToken(["say", th.id, `--text=${text}`, "--json"]));
        if (out.sent !== true) throw new Error(out.reason || "it wasn't sent");
        if (this.view.input.value().trim() === text) this.view.input.set_value("");
        this.note = null;
        cx.timer.after(1000, (cx) => this.read(th.id, cx));
      } catch (e) {
        this.note = { text: `Not sent: ${why(e)}`, error: true };
      } finally {
        this.sending = false;
        cx.notify();
      }
    });
  }

  // An option on a card: the answer goes through attention.py with the panel's token, as the
  // Attention panel sends it. A permission prompt, and an item that runs a command when approved, are
  // answered there, where the call is shown: checked again here, from the item as it is now.
  answer(card, option, cx) {
    if (card.busy || card.answered) return;
    card.busy = true;
    card.error = null;
    cx.spawn(async (cx) => {
      try {
        const item = await this.attention(["show", card.id, "--json"]);
        if (item.relay || item.policy_request) {
          throw plain("It is a permission prompt: answer it in the Attention panel, where the call is shown.");
        }
        if (item.action) throw plain("It runs a command when approved: answer it in the Attention panel, where the command is shown.");
        const token = await this.token();
        if (!token) throw plain("Not sent: the panel's token is missing, so the answer wouldn't be yours. Run core/bin/chat.py install-mod.");
        const out = await this.attention(["answer", card.id, "--data", JSON.stringify({ choice: option }),
          `--panel-token=${token}`]);
        card.answered = option;
        card.result = out.ok || "Sent.";
        this.loadInbox(cx);
      } catch (e) {
        card.error = e?.plain ? e.message : `Not sent: ${why(e)}`;
      } finally {
        card.busy = false;
        cx.notify();
      }
    });
  }
}
