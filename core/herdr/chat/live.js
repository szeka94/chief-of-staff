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
//   slash <thread> --json               what that thread's agent can run with "/": commands, skills
//   voice serve|start|stop|wait|cancel|speak|hush --json   the microphone and read-aloud (voice.js)
// and the Attention CLI (core/bin/attention.py) for the inbox and for answering a card. Two secrets
// in Herdr's home show the CLI it is the owner's window (core/lib/chat/owner.py): the read token goes
// with read and traffic, which run all the time, on the CLI's stdin and never on a command line; the
// panel's token (attention.py TOKEN) goes as an argument only with say and answer, when the owner clicks.
//
// It never falls back to made-up data: no home, a CLI of another release, or chat switched off is
// one plain sentence in the window. Nothing is retried on its own: a refused message stays in the
// box with the reason.
import { exec, appHome, readTextFile, watchFolder, run, checking, spaces, panes, notify } from "herdr";
import { InputState } from "gpui-base";
import { Voice } from "./voice.js";
import { wordsOnly } from "./blocks.js";

export const VERSION = 6;          // what this window needs of chat.py `version`, raised together
const POLL_MS = 5000;              // the shown thread is read this often while nothing watches it
const SLOW_TICKS = 6;              // …and every this many ticks even then; threads, inbox and traffic too
const LIMIT = 200;                 // events per read
const MAX_ROWS = 400;              // rows kept per thread: older ones leave the top
const TRAFFIC_KEEP = 50;
const BODY_MAX = 8000;             // a hub message's body shown, at most (as much as `read` gives)
const MAX_IMAGES = 5;              // images with one message, as `say` takes them
const WATCH_PAUSE_MS = 100;        // bound burst reads, without delaying the first change
const LOST_MS = 60000;             // a sent message the agent hasn't taken in after this long: "receipt unconfirmed"
const LOST_WORKING_MS = 300000;    // …or this long while it is working (it takes messages in between steps)
const READ_TOKEN = "cos-chat-read-token";   // chat/owner.py READ_FILE, made by chat.py install-mod
const CHAT_TAB = "chat";                     // a thread's chat tab in its space (core/lib/chat/dock.py TAB)

// Show a thread's terminal. A chat in a space's view asks the view's header for its terminal face
// (core/herdr/space-view); docked as a tab, the agent's tab is selected.
export function showTerminal(th, face = false) {
  if (face) run("space-view.terminal");
  else {
    run("tab.select", { id: th.tab_id });
    if (th.kind === "session") run("pane.focus", { terminal: th.agent });
  }
}

const STDIN_FROM = 'exec "$@" < "$0"';      // sh -c STDIN_FROM <file> <program> <args…>: the file is its stdin

// What a card approves, as `attention.py show` gives the item: the command it runs when approved
// (an action), else its body, which holds the call of a permission prompt or a pi request exactly.
function callOf(item) {
  if (item.action) {
    return { command: String(item.action.command ?? ""), approves: String(item.approves || ""),
      minutes: Number(item.grant_minutes) || 0, revision: String(item.action_revision || ""), updated: item.updated || "" };
  }
  return { text: String(item.body || ""), updated: item.updated || "" };
}

function sameCall(a, b) {
  return Boolean(a && b) && a.command === b.command && a.revision === b.revision && a.text === b.text;
}

// An item whose answer allows or runs a call: its card shows the call before it offers an answer.
function approvesACall(item) {
  return Boolean(item.relay || item.policy_request || item.action || item.panel_only);
}

function plain(message) {
  return Object.assign(new Error(message), { plain: true });
}

function why(e) {
  return String(e?.message ?? e);
}

// An image the window kept (chat.py image) is a file in IMAGES under Herdr's home; `say` types its
// path after the words. Claude Code may record such a path as "[Image #1]" (and the image) instead.
const IMAGES = "cache/chat/";
const IMAGE_TAG = /\[Image #\d+\]/g;
const IMAGE_FILE = /\.(png|jpe?g|gif|webp)$/i;

// Pasted text, as Claude Code records it in the owner's message: `<pasted_content id="…">` before it
// and `</pasted_content id="…">` (or `</pasted_content>`) after, the id random. The owner never saw
// the tags: the window shows what is inside, in place, beside anything typed around it.
const PASTED = /<pasted_content(?:\s+id="[^"]*")?\s*>\n?([\s\S]*?)\n?<\/pasted_content(?:\s+id="[^"]*")?\s*>/g;

export function unwrapPasted(text) {
  return String(text).replace(PASTED, (_all, inner) => inner);
}

// Text compared loosely: the same words, whatever the spacing or line breaks (a terminal may fold
// what was typed in).
function loose(text) {
  return String(text).replace(/\s+/g, " ").trim();
}

// `say` may take over a minute: hc holds a send while someone has unsent text in that terminal, at
// most a minute after their last key (chat/say.py SEND_TIMEOUT, 75 s, is how long the CLI waits).
// An agent at work takes it in at once. A send still going after HELD_MS is being held, and says so.
const SAY_TIMEOUT_MS = 90000;
const HELD_MS = 5000;
const SETTLE_SLACK_MS = 5000;      // an owner message recorded this soon before a sent one was sent may still be it

// What an owner message says and shows: its words without image paths or tags, and its images
// ({image, path} for one of the window's own, drawn as a thumbnail; {} for one known only by count).
function owned(text, count) {
  const images = [];
  const words = [];
  for (const line of unwrapPasted(text).split("\n")) {
    const at = line.trim().indexOf(`/${IMAGES}`);
    if (at > 0 && IMAGE_FILE.test(line.trim()) && !/\s/.test(line.trim())) {
      images.push({ image: line.trim().slice(at + 1), path: line.trim() });
    } else words.push(line);
  }
  const tags = (words.join("\n").match(IMAGE_TAG) || []).length;
  for (let n = images.length; n < Math.max(count || 0, tags); n++) images.push({});
  return { text: words.join("\n").replace(IMAGE_TAG, "").trim(), images };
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
    this.activity = new Map();  // in-flight requests, separate from the durable tool count
    this.calls = new Map();     // call id → what it drew ({step}, {out}, or {turn, blocks}), until its result comes
    this.pending = [];          // the owner's sent messages the agent hasn't taken in yet (shown dimmed)
  }

  // Show the owner's message before `say` returns. Its transcript event settles it in place, even
  // when the watch reads the owner's turn before `say` returns.
  outgoing(text, images) {
    const at = Date.now();
    const row = { id: `p-${at}-${this.pending.length}`, from: "you", text, images, at, pending: true, sending: true };
    this.pending.push(row);
    return row;
  }

  // Sent messages still not in the record after `wait` ms (or all of them, `wait` 0: the session
  // changed) are "receipt unconfirmed": typed into a terminal that wasn't taking them (a suspended Claude
  // Code, say). They stay until the owner resends or dismisses them; one that lands still settles.
  lose(wait, now = Date.now()) {
    for (const p of this.pending) {
      if (!p.sending && !p.lost && now - (p.acceptedAt ?? p.at) >= wait) p.lost = true;
    }
  }

  drop(row) {
    this.pending = this.pending.filter((p) => p !== row);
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
      this.turn = { id: `e-${e.id}`, from: "reply", at, began: at, status: "done", blocks: [], text: "",
        trace: { steps: [], shown: 0, started: 0, ended: 0, open: false } };
      this.rows.push(this.turn);
    }
    if (at) this.turn.at = at;
    return this.turn;
  }

  one(e) {
    if (!e || typeof e !== "object") return;
    const id = `e-${e.id}`, at = stamp(e.at);
    if (e.type === "owner") {
      const said = owned(e.text ?? "", e.images);
      // The row it was waiting in keeps its id, so it settles in place instead of appearing again,
      // and its thumbnails where the record has only "[Image #1]".
      const words = loose(said.text);
      const n = this.pending.findIndex((p) => (!at || at >= p.at - SETTLE_SLACK_MS)
        && loose(unwrapPasted(p.text)) === words && p.images.length === said.images.length);
      const was = n >= 0 ? this.pending.splice(n, 1)[0] : null;
      // The agent takes sent messages in, in order, together when they queued: any still waiting that
      // was sent before this one was recorded came in with it (or as part of it), and waits no more.
      if (at) this.pending = this.pending.filter((p) => p.sending || p.failure || p.at > at + SETTLE_SLACK_MS);
      this.push({ id: was?.id || id, from: "you", recorded: Boolean(was), text: said.text, images: was?.images.length ? was.images : said.images, at });
    }
    else if (e.type === "assistant") {
      const m = this.reply(e);
      m.blocks.push({ type: "md", text: String(e.text ?? "") });
      m.text = m.text ? `${m.text}\n\n${e.text}` : String(e.text ?? "");
    } else if (e.type === "activity") {
      if (!e.call) this.activity.clear();
      else if (e.active) this.activity.set(e.call, { id, at });
      else this.activity.delete(e.call);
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
      // via "team": a message from another session of Claude Code's team, not the hub; a folded one
      // (a session's "finished") shows its title until it is opened.
      this.push({ id, from: "agent", agent: String(e.from ?? ""), kind: String(e.kind ?? ""), title: String(e.title ?? ""),
        at, team: e.via === "team", fold: e.fold === true, body, open: false });
    } else if (e.type === "hub_out") {
      // What this agent sent, drawn as the card a received one is, with its body to open.
      const body = typeof e.body === "string" ? e.body.slice(0, BODY_MAX) : "";
      const out = { id, from: "out", to: String(e.to ?? ""), kind: String(e.kind ?? ""), title: String(e.title ?? ""), at,
        failed: "", team: e.via === "team", body, open: false };
      this.push(out);
      this.calls.set(e.call, { out });
    } else if (e.type === "notice") {
      // A line the harness wrote (a background task ended, a terminal exited, an interruption): one
      // quiet line, its details (status, task, output file) folded under it when it has any.
      const detail = typeof e.detail === "string" ? e.detail.slice(0, BODY_MAX) : "";
      // A slash command the owner sent (/clear, /model, a skill) is recorded as this notice, not as
      // their words: it settles the oldest sent message that is that command, even one marked not
      // delivered by the new session /clear starts. Only that one: a command runs at once, while a
      // message sent before it may still wait for the agent's turn to end.
      if (typeof e.command === "string" && e.command) {
        const n = this.pending.findIndex((p) => (!at || at >= p.at - SETTLE_SLACK_MS)
          && loose(unwrapPasted(p.text)).split(" ")[0] === e.command);
        if (n >= 0) this.pending.splice(n, 1);
      }
      this.push({ id, from: "notice", text: String(e.text ?? ""), at, kind: String(e.kind ?? ""), detail, open: false });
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
      const refused = drawn.out.team ? "it failed" : "the hub refused it";
      drawn.out.failed = `${drawn.out.kind === "started" ? "not started" : "not sent"}: ${e.status === "denied" ? "denied" : refused}${reason}`;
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
    this.work = [];
    this.selected = null;       // a thread id
    this.reads = {};            // thread id → what was read of it
    this.slash = {};            // thread id → {list, asking}: what its agent can run with "/"
    this.cardsById = {};        // item id → the card drawn for it (what was clicked stays on it)
    this.inbox = null;          // the open Attention items, from attention.py list
    this.inboxError = null;
    this.queue = { watching: null };   // the Attention queue's folder, while it is watched
    this.traffic = null;        // newest first
    this.trafficCursor = null;
    this.trafficReason = "";
    this.note = null;           // the composer's {text, error}: a refused message's reason
    this.sending = false;
    this.mic = new Voice(this);  // the microphone and read-aloud, when [chat] voice is on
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
      this.mic.configure(v.voice);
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
    this.view.autoFocus(cx);
    if (this.problem || this.connecting || !this.view.visible()) return;
    const slow = ++this.ticks % SLOW_TICKS === 0;
    const shown = this.reads[this.selected];
    if (this.selected && (slow || !shown?.watching || shown.missed)) this.read(this.selected, cx);
    if (!slow) return;
    cx.spawn(async (cx) => {
      try { await this.loadThreads(); } catch (e) { if (e.plain) this.problem = e.message; }   // else: the list as it was
      // The settings again, so [chat] voice and voice_send apply without reloading the window.
      try { const v = await this.chat(["version", "--json"]); if (v.version === VERSION) this.mic.configure(v.voice); } catch { /* as they were */ }
      cx.notify();
    });
    if (!this.queue.watching) this.loadInbox(cx);
    if (this.view.panel) this.loadTraffic(cx);
  }

  // --- the CLIs ------------------------------------------------------------------------------------

  // `python`: the interpreter to run it with (voice passes the CLI's own, for speed).
  async call(cli, args, timeout = 60000, python = "python3") {
    return parsed(await exec(python, [cli, ...args], { timeout }));
  }

  chat(args, timeout, python) {
    return this.call(`${this.home}/core/bin/chat.py`, ["--home", this.home, ...args], timeout, python);
  }

  // A file in this thread's viewer, beside the chat (blocks.js viewFile): chat.py view --overlay. A failure is a toast.
  async overlay(path) {
    try {
      await this.chat(["view", path, "--thread", this.view.pinned, "--overlay", "--json"]);
    } catch (e) {
      notify({ title: "Not shown", body: why(e), level: "error" });
    }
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
      if (pinned.startsWith("agent:") && !this.list.some((th) => th.id === pinned)) {
        this.list.push({ id: pinned, title: "Agent session", kind: "session", running: false });
      }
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
      loaded: false, reading: false, again: false, watching: null, session: "" };
    return this.reads[id];
  }

  // The thread's new events, from where the last read ended (all of them again after a reset).
  read(id, cx) {
    const r = this.readOf(id);
    if (r.reading) { r.again = true; return; }
    r.missed = false;
    r.reading = true;
    let changed = true;
    cx.spawn(async (cx) => {
      try {
        const args = ["read", id, "--json", "--limit", String(LIMIT)];
        if (r.cursor) args.push("--after", r.cursor);
        const started = Date.now();
        const out = await this.reading(args);
        // Keep only durations, in memory. This measures the CLI round trip, not paint.
        r.durations ??= [];
        r.durations.push(Math.max(0, Date.now() - started));
        if (r.durations.length > 50) r.durations.shift();
        changed = !r.loaded || r.error || out.reset || out.events?.length ||
          r.session !== out.session || r.state !== out.state || r.detail !== out.detail ||
          JSON.stringify(r.attention) !== JSON.stringify(out.attention || []);
        // A new session (a restart): what was sent to the old one won't come.
        if (typeof out.session === "string" && out.session) {
          if (r.session && out.session !== r.session) r.timeline.lose(0);
          r.session = out.session;
        }
        if (out.reset) {
          const waiting = r.timeline.pending;
          r.timeline = new Timeline();
          r.timeline.pending = waiting;
        }
        const first = !r.loaded;
        r.timeline.add(Array.isArray(out.events) ? out.events : []);
        this.mic.heard(id, first, cx);
        r.cursor = typeof out.cursor === "string" ? out.cursor : "";
        r.state = out.state;
        r.detail = out.detail;
        r.attention = Array.isArray(out.attention) ? out.attention : [];
        this.prepare(r.attention, cx);
        r.error = null;
        r.loaded = true;
        r.transcript = out.transcript || null;
        if (id === this.selected && typeof out.folder === "string" && out.folder.startsWith("/")) {
          // The session record's folder: read again on a change while the thread is the one shown.
          this.watch(r, out.folder, (cx) => {
            if (id !== this.selected) return;
            if (this.view.visible()) this.read(id, cx);
            else r.missed = true;
          }, cx);
        } else this.stopWatch(r);
        if (id === this.selected && out.events?.length) this.view.follow();
      } catch (e) {
        r.error = `This thread can't be read: ${why(e)}`;
      } finally {
        r.reading = false;
        if (changed || r.error) cx.notify();
        if (r.again) { r.again = false; this.read(id, cx); }
      }
    });
  }

  readTiming() {
    const r = this.reads[this.selected];
    if (!r?.durations?.length) return "";
    const sorted = [...r.durations].sort((a, b) => a - b);
    const p95 = sorted[Math.ceil(sorted.length * 0.95) - 1];
    const send = r.lastSend == null ? "" : ` · last send ${r.lastSend} ms`;
    return `Chat reads · p95 ${p95} ms · ${sorted.length} sample${sorted.length === 1 ? "" : "s"} · ${r.watching ? "watch" : "poll"}${send}`;
  }

  stopWatch(holder) {
    if (!holder) return;
    holder.watching = null;
    holder.watchCall?.cancel();
    holder.watchCall = null;
  }

  // Keep the watch armed during a burst. Read immediately, then at most once per
  // interval while dirty. read() also coalesces events during a slow CLI call.
  watch(holder, folder, reload, cx) {
    if (holder.watching === folder) return;
    this.stopWatch(holder);
    holder.watching = folder;
    const generation = holder.generation = (holder.generation || 0) + 1;
    const current = () => generation === holder.generation && holder.watching === folder;
    cx.spawn(async (cx) => {
      let cooling = false, dirty = false;
      const flush = (cx) => {
        if (!current()) return;
        cooling = dirty;
        if (!dirty) return;
        dirty = false;
        cx.timer.after(WATCH_PAUSE_MS, flush);
        reload(cx);
      };
      while (current()) {
        try {
          holder.watchCall = watchFolder(folder);
          const paths = await holder.watchCall;
          if (!current()) return;
          // All Codex sessions started on a day can share one directory.
          // Herdr reports the folder itself when a batch overflows.
          if (holder.transcript && paths?.length && !paths.includes(folder) &&
              !paths.includes(holder.transcript)) continue;
        } catch {
          if (current()) {
            holder.watching = null;
            if (dirty) reload(cx);
          }
          return;
        }
        dirty = true;
        if (!cooling) flush(cx);
      }
    });
  }

  loadInbox(cx) {
    cx.spawn(async (cx) => {
      try {
        const out = await this.attention(["list", "--json"]);
        this.inbox = Array.isArray(out.items) ? out.items : [];
        this.prepare(this.inbox, cx);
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
        this.workError = out.work_error;
        this.work = Array.isArray(out.work) ? out.work : [];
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
        this.workError = "Work history unavailable";
        this.work = [];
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

  // What the shown thread's agent can run with "/" (chat.py slash): its commands and skills.
  slashList() {
    return this.slash[this.selected]?.list || [];
  }

  // Asked again each time the composer's list opens; the last answer shows meanwhile. A failure
  // keeps it as it was: a name typed is sent as typed all the same.
  loadSlash(cx) {
    const id = this.selected;
    if (!id || !this.thread()?.running) return;
    const held = (this.slash[id] ||= { list: [], asking: false });
    if (held.asking) return;
    held.asking = true;
    cx.spawn(async (cx) => {
      try {
        const out = await this.chat(["slash", id, "--json"]);
        held.list = (Array.isArray(out.commands) ? out.commands : [])
          .filter((c) => typeof c?.name === "string" && /^\/\S+$/.test(c.name))
          .map((c) => ({ name: c.name, about: String(c.about ?? ""), kind: c.kind === "skill" ? "skill" : "command" }));
      } catch { /* kept */ }
      held.asking = false;
      cx.notify();
    });
  }

  select(id, cx) {
    const th = this.list.find((x) => x.id === id);
    if (!th || id === this.selected) return;
    if (th.kind === "session") {
      cx.spawn(async (cx) => {
        try {
          await this.chat(["dock", th.id, "--focus", "--json"]);
        } catch (e) {
          this.note = { text: why(e), error: true };
          cx.notify();
        }
      });
      return;
    }
    if (this.view.pinned) {
      // Docked, the tab shows its own thread: another one is shown in its own space's chat tab,
      // else in its agent's tab.
      const space = spaces().find((sp) => sp.name === th.space);
      const tab = space?.tabs?.find((tb) => tb.name === CHAT_TAB)?.id || th.tab_id;
      if (tab) run("tab.select", { id: tab });
      return;
    }
    if (this.selected !== id) this.stopWatch(this.reads[this.selected]);
    this.selected = id;
    this.note = null;
    try { localStorage.setItem("chat.thread", id); } catch { /* not remembered */ }
    this.read(id, cx);
    this.view.follow(true);
  }

  rows() {
    const r = this.reads[this.selected];
    if (!r) return [];
    let rows = r.timeline.rows;
    // The last reply of a working agent, with a call still out, is the one being written.
    const last = rows[rows.length - 1];
    if (last?.from === "reply") {
      const busy = this.thread()?.status === "working" && last.trace.steps.some((s) => !s.done);
      last.status = busy ? "working" : "done";
    }
    if (this.thread()?.status === "working" && r.timeline.activity.size) {
      const current = r.timeline.activity.values().next().value;
      rows = rows.concat({ ...current, from: "notice", text: "Running tools…" });
    }
    if (!r.timeline.pending.length) return rows;
    r.timeline.lose(this.thread()?.status === "working" ? LOST_WORKING_MS : LOST_MS);
    return rows.concat(r.timeline.pending);
  }

  loaded() {
    return Boolean(this.reads[this.selected]?.loaded);
  }

  // The card for an Attention item, kept across reads so what was clicked and typed on it stays.
  // One that allows or runs a call (a permission prompt, a pi request, a command) shows that call,
  // read with `show` (prepare), and offers its answers only once the call is drawn.
  cardOf(item) {
    const card = this.cardsById[item.id] ??= { picks: {}, inputs: {} };
    Object.assign(card, item);
    card.prompt = card.prompt || approvesACall(item);
    return card;
  }

  // Ready the cards of these items, from a task (a render may not make a text box): a box for each
  // question that takes a typed answer, and for an item answered only in words; and the call of one
  // that approves a call, read again when the item changed.
  prepare(items, cx) {
    for (const item of items) {
      if (!item?.id) continue;
      const card = this.cardOf(item);
      for (const q of card.questions || []) {
        if (q?.free) card.inputs[q.id] ??= this.field(card, q.options?.length ? "…or type an answer" : "Your answer");
      }
      if (wordsOnly(card)) card.inputs[""] ??= this.field(card, "Your answer");
      if (card.prompt && !card.answered && card.call?.updated !== (item.updated || "")) this.readCall(card, cx);
    }
  }

  // A box on a card. It keeps the keys while it has them (the view's key handler stands aside for
  // it), Enter sends the card, and Esc goes back to the composer (main.js).
  field(card, placeholder) {
    const state = InputState.new({ placeholder });
    state.on("focus", () => { this.view.cardField = state; });
    state.on("blur", () => { if (this.view.cardField === state) this.view.cardField = null; });
    state.on("submit", (_e, cx) => this.submitCard(card, cx));
    return state;
  }

  // Whether this box is on a card still open: one of the thread's items or the inbox's, not answered.
  openField(state) {
    const open = [...(this.reads[this.selected]?.attention || []), ...(this.inbox || [])];
    return open.some((i) => {
      const c = this.cardsById[i.id];
      return c && !c.answered && Object.values(c.inputs).includes(state);
    });
  }

  readCall(card, cx) {
    if (card.reading) return;
    card.reading = true;
    cx.spawn(async (cx) => {
      try {
        card.call = callOf(await this.attention(["show", card.id, "--json"]));
        card.callError = null;
      } catch (e) {
        card.callError = `The call can't be read: ${why(e)}`;
      } finally {
        card.reading = false;
        cx.notify();
      }
    });
  }

  cards() {
    return (this.reads[this.selected]?.attention || []).map((item) => this.cardOf(item));
  }

  item(id) {
    const found = (this.reads[this.selected]?.attention || []).find((i) => i.id === id)
      || (this.inbox || []).find((i) => i.id === id);
    if (found) return this.cardOf(found);
    return this.cardsById[id]?.answered ? this.cardsById[id] : null;   // answered here: it says what was sent
  }

  // What the owner must be able to read about the thread shown, first things first.
  banner() {
    const th = this.thread(), r = this.reads[this.selected];
    if (!th) return null;
    if (r?.error) return { text: r.error, error: true };
    if (!th.running || r?.state === "stopped") return { text: th.kind === "session"
      ? "This conversation is no longer attached to its terminal. Open the current session from Team."
      : "Not running: start it from its space." };
    if (th.status === "blocked") {
      return { text: "Waiting on a prompt in its terminal.", button: th.tab_id ? { id: "chat-open-terminal", label: "Open terminal",
        click: () => showTerminal(th, this.view.face) } : undefined };
    }
    if (r?.state === "no-transcript") return { text: "Running, but its conversation can't be read: no transcript was found." };
    if (r?.detail === "none") {
      return { text: "The conversation is hidden: the window's read token is missing. Run core/bin/chat.py install-mod in your manager home." };
    }
    return null;
  }

  // Open terminal, docked: the agent's terminal (showTerminal). Null while it has none.
  terminal() {
    const th = this.thread();
    if (th?.kind === "session" && this.reads[th.id]?.state === "stopped") return null;
    return this.view.pinned && th?.running && th.tab_id ? () => showTerminal(th, this.view.face) : null;
  }

  hint() {
    const th = this.thread();
    return th ? `Enter sends to ${th.title}: typed into its terminal as your message · Shift+Enter: new line`
      + (this.mic.on ? " · Ctrl+I: talk" : "") : null;
  }

  // Voice (voice.js): the same calls the scripted source answers, so the view drives both alike.
  get voice() { return this.mic.shown; }
  voiceOn() { return this.mic.on; }
  startVoice(cx) { this.mic.start(cx); }
  endVoice(send, cx) { this.mic.stop(send, cx); }
  readAloud() { return this.mic.aloud; }
  toggleReadAloud(cx) { this.mic.toggleAloud(cx); }

  canSend() {
    const th = this.thread();
    return Boolean(th?.running && (th.kind !== "session" || this.reads[th.id]?.state !== "stopped")) && !this.sending;
  }

  // Who an agent id on the hub is, from the directory: {name, initiative, role} in plain words.
  describe(m) {
    if (m.team) return { name: m.agent || "?", initiative: "", role: "teammate" };
    const a = this.team.find((x) => x.id === m.agent);
    if (!a) return { name: m.agent || "?", initiative: "", role: "on the hub" };
    if (a.role === "manager") return { name: "manager", initiative: "", role: "the manager" };
    return { name: a.role === "initiative-manager" && a.initiative ? a.initiative : a.id, initiative: a.initiative || "",
      role: `${String(a.role || "agent").replace(/-/g, " ")}${a.initiative ? ` in ${a.initiative}` : ""}` };
  }

  // --- what the owner does -------------------------------------------------------------------------

  // Clear the composer as the message enters the log. A refusal can restore its draft if the
  // owner has not started another one. Otherwise the failed row retains the message and images.
  submit(raw, cx) {
    const text = raw.trim();
    const input = this.view.input.value();
    const images = this.view.images.slice();
    const thread = this.selected;
    const fromInput = input.trim() === text;
    const outgoing = this.deliver(text, images, cx, { restore: () => {
      if (this.selected !== thread || this.view.input.value() || this.view.images.length) return false;
      if (fromInput) this.view.input.set_value(input);
      this.view.images = images;
      return fromInput || Boolean(images.length);
    } });
    if (!outgoing) return;
    if (fromInput) this.view.input.set_value("");
    this.view.images = [];
  }

  // A "receipt unconfirmed" message, typed in again: it waits as a new one.
  resend(row, cx) {
    this.deliver(row.text, (row.images || []).filter((img) => img.path), cx, { previous: row });
  }

  dismiss(row) {
    this.reads[this.selected]?.timeline.drop(row);
  }

  deliver(text, images, cx, { previous, restore } = {}) {
    const th = this.thread();
    if ((!text && !images.length) || !th || !this.canSend()) return false;
    this.sending = true;
    this.note = null;
    const read = this.readOf(th.id);
    if (previous) read.timeline.drop(previous);
    const row = read.timeline.outgoing(text, images);
    this.view.follow(true);
    cx.timer.after(HELD_MS, (cx) => {
      if (!row.sending || !read.timeline.pending.includes(row)) return;
      row.held = true;
      cx.notify();
    });
    cx.spawn(async (cx) => {
      try {
        const out = await this.chat(await this.withToken(["say", th.id, `--text=${text}`,
          ...images.map((img) => `--image=${img.path}`), "--json"]), SAY_TIMEOUT_MS);
        if (out.sent !== true) throw new Error(out.reason || "it wasn't sent");
        row.acceptedAt = Date.now();
        read.lastSend = Math.max(0, row.acceptedAt - row.at);
        cx.timer.after(1000, (cx) => this.read(th.id, cx));
        cx.timer.after(LOST_MS + 1000, (cx) => cx.notify());   // say "receipt unconfirmed" even when nothing else redraws
      } catch (e) {
        if (read.timeline.pending.includes(row)) {
          const failure = `Not sent: ${why(e)}`;
          if (restore?.()) {
            read.timeline.drop(row);
            this.note = { text: failure, error: true };
          } else {
            row.failure = failure;
            row.lost = true;
          }
        }
      } finally {
        row.sending = false;
        this.sending = false;
        cx.notify();
      }
    });
    cx.notify();
    return true;
  }

  // Ctrl+V with an image on the clipboard: the CLI keeps it where the window can draw it.
  pasteImage(cx) {
    this.keepImages([["image", "clip", "--json"]], cx);
  }

  // Files dropped on the composer: the images among them, copied the same way.
  dropImages(paths, cx) {
    const files = (paths || []).filter((p) => IMAGE_FILE.test(p));
    if (!files.length) {
      this.note = { text: "Only images (png, jpg, gif, webp) can be sent here.", error: true };
      cx.notify();
      return;
    }
    this.keepImages(files.map((p) => ["image", "add", p, "--json"]), cx);
  }

  keepImages(calls, cx) {
    cx.spawn(async (cx) => {
      for (const args of calls) {
        if (this.view.images.length >= MAX_IMAGES) {
          this.note = { text: `At most ${MAX_IMAGES} images go with one message.`, error: true };
          break;
        }
        try {
          const out = await this.chat(args);
          if (typeof out.path !== "string" || typeof out.image !== "string") throw new Error("the CLI kept no image");
          this.view.images.push({ path: out.path, image: out.image });
          this.note = null;
        } catch (e) {
          this.note = { text: `No image: ${why(e)}`, error: true };
        }
      }
      cx.notify();
    });
  }

  // An option on a card: the answer goes through attention.py with the panel's token, as the
  // Attention panel sends it. A card with questions, or answered in words, sends with `submitCard`.
  answer(card, option, cx) {
    if (card.questions?.length) {                     // picked; Submit sends it with the questions
      card.choice = card.choice === option ? "" : option;
      cx.notify();
      return;
    }
    this.send(card, { choice: option }, option, cx);
  }

  pick(card, qid, option, cx) {
    if (card.picks[qid] === option) delete card.picks[qid]; else card.picks[qid] = option;
    cx.notify();
  }

  // Submit on a card with questions or a written answer: what was picked and typed, as the panel's
  // payload ({choice, answers, note}).
  submitCard(card, cx) {
    const answers = { ...card.picks };
    for (const [qid, state] of Object.entries(card.inputs)) {
      const typed = state.value().trim();
      if (qid && typed) answers[qid] = typed;
    }
    const note = card.inputs[""]?.value().trim() || "";
    if (wordsOnly(card) && !note) {                   // the CLI would refuse it: say so here, send nothing
      card.error = "Write your answer in the box first.";
      cx.notify();
      return;
    }
    const payload = { ...(card.choice ? { choice: card.choice } : {}), ...(card.questions?.length ? { answers } : {}),
      ...(note ? { note } : {}) };
    const said = [card.choice, ...Object.values(answers), note].filter(Boolean).join(" · ");
    this.send(card, payload, said.length > 80 ? `${said.slice(0, 79)}…` : said, cx);
  }

  // An error item's two buttons: Done tells its agent it was done (no note needed); Dismiss drops it.
  doneCard(card, cx) {
    this.send(card, {}, "Done", cx);
  }

  dismissCard(card, cx) {
    this.send(card, null, "Dismissed", cx);
  }

  // Send one answer, or with a null payload drop the item. A card that approves a call answers only
  // the call it shows: the item is read again first, and a call that changed (or an item that
  // became one) is drawn instead of answered.
  // A command goes with the revision drawn, which the CLI checks too. A permission prompt's answer
  // becomes the verdict its hub gives Claude Code's prompt, as the panel's does.
  send(card, payload, label, cx) {
    if (card.busy || card.answered) return;
    if (card.prompt && !card.call) return;            // its call isn't drawn yet: nothing to approve
    card.busy = true;
    card.error = null;
    cx.spawn(async (cx) => {
      try {
        const item = await this.attention(["show", card.id, "--json"]);
        if (card.prompt || approvesACall(item)) {
          const now = callOf(item);
          if (!sameCall(card.call, now)) {
            card.prompt = true;
            card.call = now;
            throw plain("Not sent: the call changed since it was drawn. Read it below, then answer.");
          }
        }
        const token = await this.token();
        if (!token) throw plain("Not sent: the panel's token is missing, so the answer wouldn't be yours. Run core/bin/chat.py install-mod.");
        const args = payload ? ["answer", card.id, "--data", JSON.stringify(payload), `--panel-token=${token}`]
          : ["drop", card.id, `--panel-token=${token}`];
        if (payload && card.call?.revision) args.push(`--action-revision=${card.call.revision}`);
        const out = await this.attention(args);
        card.answered = label;
        card.dropped = !payload;
        // Its box goes with the answer: the keyboard goes back to the composer.
        if (Object.values(card.inputs).includes(this.view.cardField)) this.view.input.focus();
        card.result = out.said || out.ok || "Sent.";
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
