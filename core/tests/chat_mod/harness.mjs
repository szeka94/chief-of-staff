// Runs the chat mod (core/herdr/chat/main.js) under Node with stand-ins for Herdr's modules, clicks
// it, and prints what it drew and what it asked of Herdr as JSON (test_chat_mod.py asserts on it).
//
//   node harness.mjs <scenario>           the CLI answers from fixtures/ (spec: docs/design/chat.md)
//   node harness.mjs real <Herdr home>    the real CLI, in the home that Herdr home's cos-home names
//                                         (real-shop: open shop's thread; real-say: send in it;
//                                         real-answer: the Manager's shown card's first option;
//                                         test_chat_e2e.py builds that home and its stand-in hc)
//   node harness.mjs tour                 the demo tour's chat button, clicked
//
// As in Herdr (and attention_mod/harness.mjs), the cx a click or a render gets goes stale when the
// call returns; the one cx.spawn and cx.timer hand out stays good across awaits. Timers with a delay
// fire only when a scenario ticks; `every` timers never do.
import { register } from "node:module";
import { readFileSync } from "node:fs";
import { element } from "./gpui-kit.mjs";
import { world } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
globalThis.window = { paint_path: () => element(), mouse_position: () => ({ x: 30, y: 40 }) };
const ROOT = new URL("../../../", import.meta.url);
const FIXTURES = new URL("fixtures/", import.meta.url);
const HOME = "/srv/cos-home";
// The two secrets' file names in Herdr's home, from the one place each is defined: the panel's token
// (attention.py TOKEN) and the window's read token (chat/owner.py READ_FILE).
const TOKEN = /^TOKEN = "([^"]+)"/m.exec(readFileSync(new URL("core/lib/attention.py", ROOT), "utf8"))[1];
const READ_TOKEN = /^READ_FILE = "([^"]+)"/m.exec(readFileSync(new URL("core/lib/chat/owner.py", ROOT), "utf8"))[1];

const errors = [];
process.on("unhandledRejection", (e) => errors.push(`unhandled: ${e?.message ?? e}`));
const task = { cancel() {}, is_done: () => false };
const held = [];

function adopt(result, where) {
  if (result && typeof result.then === "function") result.catch((e) => errors.push(`${where}: ${e?.message ?? e}`));
}

function asyncCx() {
  const cx = {
    notify() {},
    focus_handle: () => ({}),
    spawn(body) { adopt(body(cx), "task"); return task; },
    timer: {
      after(ms, f) {
        const fire = () => adopt(f(cx), "timer");
        if (ms > 0) held.push(fire); else setTimeout(fire, 0);
        return task;
      },
      every() { return task; },
    },
    stop_propagation() {},
    write_to_clipboard(text) { world.clipboard = text; },
    bind_keys(keys) { world.bindings.push(...keys); return 1; },
  };
  return cx;
}

function oneCall(call) {
  let live = true;
  const guard = (f) => (...args) => {
    if (!live) throw new Error("stale context: the call that made this cx has returned");
    return f(...args);
  };
  const inner = asyncCx();
  const cx = {
    notify: guard(() => {}),
    spawn: guard((body) => { adopt(body(inner), "task"); return task; }),
    stop_propagation: guard(() => {}),
    open_url: guard((url) => { world.openedUrl = url; }),
    write_to_clipboard: guard((text) => { world.clipboard = text; }),
  };
  Object.defineProperty(cx, "timer", { get: guard(() => inner.timer) });
  try {
    return call(cx);
  } finally {
    live = false;
  }
}

const idle = async () => { for (let i = 0; i < 60; i++) await new Promise((r) => setTimeout(r, 0)); };

async function tick(times = 1) {
  for (let n = 0; n < times; n++) {
    for (const f of held.splice(0)) f();
    await idle();
  }
}

function find(el, id, ancestors) {
  const node = el?.node;
  if (!node) return null;
  if (node.id === id) return node;
  for (const kid of node.kids) {
    const found = find(kid, id, ancestors);
    if (found) {
      ancestors?.push(node);
      return found;
    }
  }
  return null;
}

// Every text drawn (children and Markdown) and every element id, in drawing order.
function drawn(el, out = { texts: [], ids: [] }) {
  const node = el?.node;
  if (!node) return out;
  if (node.id) out.ids.push(node.id);
  if (typeof node.text === "string") out.texts.push(node.text);
  for (const kid of node.kids) {
    if (typeof kid === "string") out.texts.push(kid);
    else drawn(kid, out);
  }
  return out;
}

function fixture(name) {
  return JSON.parse(readFileSync(new URL(`${name}.json`, FIXTURES), "utf8"));
}

const ok = (out) => ({ code: 0, stdout: JSON.stringify(out), stderr: "" });
const refused = (out) => ({ code: 1, stdout: JSON.stringify(out), stderr: "" });

// The CLIs, answering from the fixtures. `replies` overrides one answer by command (a function of
// the arguments, or the JSON to print).
function fixtureCli(replies = {}) {
  const reads = {};
  return (script, args) => {
    if (script === "chat.py") {
      if (args[0] !== "--home" || args[1] !== HOME) return { code: 2, stdout: "", stderr: "no --home" };
      const [cmd, thread] = args.slice(2);
      if (replies[cmd]) return typeof replies[cmd] === "function" ? replies[cmd](args.slice(2)) : ok(replies[cmd]);
      if (cmd === "version") return ok(fixture("version"));
      if (cmd === "threads") return ok(fixture("threads"));
      if (cmd === "traffic") return ok(fixture("traffic"));
      if (cmd === "read") {
        reads[thread] = (reads[thread] || 0) + 1;
        return ok(fixture(args.includes("--after") ? `read-${thread}-after` : `read-${thread}`));
      }
      if (cmd === "say") return ok({ sent: true });
      if (cmd === "slash") return ok(fixture(`slash-${thread}`));
      return { code: 2, stdout: "", stderr: `unknown command ${cmd}` };
    }
    if (script === "attention.py") {
      const [cmd, id] = args;
      const reply = replies[`attention ${cmd}`];
      if (reply) return typeof reply === "function" ? reply(args) : ok(reply);
      if (cmd === "list") return ok(fixture("attention-list"));
      if (cmd === "show") return ok(fixture(`show-${id}`));
      if (cmd === "answer") return ok({ ok: "Sent to shop." });
      if (cmd === "drop") return ok({ ok: "Dropped: shop is told." });
      if (cmd === "token") return ok({});
      return { code: 2, stdout: "", stderr: `unknown command ${cmd}` };
    }
    return { code: 2, stdout: "", stderr: `unknown script ${script}` };
  };
}

async function start({ props = {}, replies = {}, linked = true, token = true, readToken = true }) {
  world.props = props;
  if (linked) world.files["/herdr/cos-home"] = `${HOME}\n`;
  if (token) world.files[`/herdr/${TOKEN}`] = "tok\n";
  if (readToken) world.files[`/herdr/${READ_TOKEN}`] = "rtok\n";
  world.cli = fixtureCli(replies);
  const { default: Chat } = await import(new URL("core/herdr/chat/main.js", ROOT).href);
  const view = new Chat();
  view.init(props, asyncCx());
  view.width = 1000;
  await idle();
  return view;
}

function draw(view) {
  return oneCall((cx) => view.render(cx));
}

// Click the element `id` as drawn now (`times` clicks before anything settles).
async function press(view, id, times = 1) {
  const node = find(draw(view), id);
  if (!node?.on.on_click) throw new Error(`no ${id} to click`);
  for (let n = 0; n < times; n++) adopt(oneCall((cx) => node.on.on_click({}, cx)), `click ${id}`);
  await idle();
}

// Typed into the box: the text, and the cursor after it.
function type(view, text) {
  view.input.set_value(text);
  view.input.set_selected_range({ start: text.length, end: text.length });
}

// "Merge it", sent, and waiting past the longest the window waits for the agent to take it in.
async function lostRow(view) {
  type(view, "Merge it");
  await press(view, "chat-send");
  for (const p of view.source.readOf("manager").timeline.pending) p.acceptedAt -= 3600000;
  if (!drawn(draw(view)).texts.some((x) => x.endsWith("receipt unconfirmed"))) throw new Error("missing receipt warning");
}

// Typed as a person would: the textarea reports the change.
function edit(view, text) {
  type(view, text);
  oneCall((cx) => view.input.handlers.change({}, cx));
}

// The log scrolled up to read (or, `end`, at its end), new events arriving, then (`pill`) the pill
// clicked: world.mid keeps what was drawn and scrolled before the click.
async function arrive(v, { end = false, pill = false } = {}) {
  v.scroll.at = { y: end ? 1500 : 200, view: 500, content: 2000 };
  v.scroll.scrolled.length = 0;
  v.source.read("manager", asyncCx());
  await idle();
  world.mid = { ids: drawn(draw(v)).ids.filter((i) => i === "chat-new-messages"), scrolled: v.scroll.scrolled.slice() };
  if (pill) await press(v, "chat-new-messages");
}

const SCENARIOS = {
  async "slow-read"(v) {
    const s = v.source, r = s.readOf("manager"), cx = asyncCx();
    const path = r.watching;
    const event = (id) => ({ id, type: "owner", text: "Turn " + id });
    r.timeline.add(Array.from({ length: 400 }, (_, n) => event(n)));
    r.transcript = path + "/active";
    type(v, "Keep this draft");
    let finish, calls = 0;
    const result = (events) => ({ ...fixture("read-manager-after"), transcript: r.transcript, events });
    s.reading = async () => ++calls === 1 ? new Promise((resolve) => { finish = resolve; }) : result([event(401)]);
    for (let i = 0; i < 8; i++) {
      world.changes.get(path)([path + "/other-" + i]);
      await Promise.resolve();
    }
    const unrelated = calls;
    world.changes.get(path)([r.transcript]);
    await idle();
    for (let i = 0; i < 20; i++) {
      world.changes.get(path)([r.transcript]);
      await Promise.resolve();
    }
    await tick();
    const during = calls;
    finish(result([event(400)]));
    await idle();
    world.mid = [unrelated, during, calls];
  },
  async "burst"(v) {
    let count = 0;
    const holder = {};
    const watch = (path) => v.source.watch(holder, path, () => count++, asyncCx());
    const change = async (path) => { world.changes.get(path)([path]); await idle(); };
    holder.transcript = "/first/active.jsonl";
    watch("/first");
    world.changes.get("/first")(["/first/unrelated.jsonl"]);
    await idle();
    if (count) throw new Error("unrelated transcript caused a reload");
    await change("/first");
    const immediate = count;
    await change("/first");
    await change("/first");
    const burst = count;
    await tick();
    const trailing = count;
    await change("/first");
    watch("/second");
    await tick();
    const stale = count;
    await change("/second");
    world.mid = [immediate, burst, trailing, stale, count];
  },
  async "tool-progress"(v) {
    const timeline = v.source.readOf("manager").timeline;
    timeline.add([{ id: "p1", type: "activity", call: "outer", active: true }]);
    world.mid = drawn(draw(v)).texts.includes("Running tools…");
    timeline.add([{ id: "p2", type: "owner", text: "Check status" },
      { id: "p3", type: "step", tool: "cos.status", summary: "120 ms", call: "inner" },
      { id: "p4", type: "step_result", status: "error", call: "inner" },
      { id: "p5", type: "activity", call: "outer", active: false }]);
    await press(v, "trace-e-p3");
  },
  async live(v) { await press(v, "trace-e-3"); },
  async hidden() {},
  async relay() {},
  // Allow on the prompt's card, drawn in the reply where `show` put it.
  async "relay-allow"(v) { await press(v, "b-e-1-1-o-0"); },
  async "relay-deny"(v) { await press(v, "card-shop.policy-r1-o-1"); },
  // The call was read and drawn; then the item holds another call: the click is refused, the new call drawn.
  async "relay-changed"(v) {
    world.cli = fixtureCli({ read: () => ok(RELAY_READ), "attention list": RELAY_LIST,
      "attention show": (args) => ok({ ...SHOWN[args[1]], body: "**Bash**: Tidy the build folder\n\n```\nrm -rf /\n```" }) });
    await press(v, "b-e-1-1-o-0");
  },
  // A card drawn as an ordinary item that has since become a permission prompt (or a command): the
  // first click draws the call instead of answering; the next answers that call.
  async "answer-relay"(v) { await press(v, "b-e-3-6-o-0"); },
  async "answer-policy"(v) { await press(v, "b-e-3-6-o-0"); },
  async "answer-relay-twice"(v) { await press(v, "b-e-3-6-o-0"); await press(v, "b-e-3-6-o-0"); },
  // A question's option picked, then Submit; a written answer typed, then Send.
  async "answer-questions"(v) {
    await press(v, "card-blog-3-q0-1");
    await press(v, "card-blog-3-submit");
  },
  async "answer-words"(v) {
    const card = v.source.cards().find((c) => c.id === "shop.words");
    card.inputs[""].set_value("Friday, after the review");
    await press(v, "card-shop.words-submit");
  },
  // A card's box keeps the keys typed in it: the view's key handler leaves them alone, Enter sends
  // the card, and Esc goes back to the composer.
  async "card-keys"(v) {
    const card = v.source.cards().find((c) => c.id === "shop.words");
    const box = card.inputs[""];
    let composer = 0;
    v.input.focus = () => { composer++; v.cardField = null; };
    const handler = () => find(draw(v), "chat").on.on_key_down;
    const key = (key_char, keystroke = key_char) => oneCall((cx) => handler()({ key_char, keystroke, modifiers: {} }, cx));
    box.handlers.focus({});                     // clicked: the box has the keyboard
    key("F"); key("r"); key("i");
    box.set_value("Fri");                         // what the native box typed in
    const typedInComposer = v.input.value();
    key(undefined, "escape");
    const afterEscape = composer;
    box.handlers.focus({});
    oneCall((cx) => box.handlers.submit({}, cx));  // Enter
    await idle();
    world.mid = { typedInComposer, afterEscape, field: v.cardField === box, composerAfterSend: composer };
  },
  async "answer-words-empty"(v) { await press(v, "card-shop.words-submit"); },
  async "answer-done"(v) { await press(v, "card-shop.hub-done"); },
  async "answer-dismiss"(v) { await press(v, "card-shop.hub-dismiss"); },
  async refused() {},
  async "card-order"() {},
  async incremental(v) { v.source.read("manager", asyncCx()); await idle(); },
  // Pasted text, as Claude Code records it: tags with a random id around it, typed words beside it.
  async pasted(v) {
    world.cli = fixtureCli({ read: () => ok({ ...fixture("read-manager-after"), events: [{ id: "paste", at: "", type: "owner",
      text: 'Look:\n<pasted_content id="b252">\nline one\n\nline two\n</pasted_content id="b252">\nand <pasted_content id="c1">this</pasted_content>' }] }) });
    v.source.read("manager", asyncCx());
    await idle();
  },
  // Sent (pasted, two paragraphs), then recorded wrapped in the paste's tags with its spacing changed.
  async "say-pasted-settles"(v) {
    type(v, "line one\n\nline two");
    await press(v, "chat-send");
    world.cli = fixtureCli({ read: () => ok({ ...fixture("read-manager-after"), events: [{ id: "paste", at: new Date().toISOString(),
      type: "owner", text: '<pasted_content id="b9">\nline one\nline two\n</pasted_content id="b9">' }] }) });
    v.source.read("manager", asyncCx());
    await idle();
  },
  // Sent, then another owner message recorded after it was sent: it came in with that one.
  async "say-settled-by-later"(v) {
    type(v, "Merge it");
    await press(v, "chat-send");
    world.cli = fixtureCli({ read: () => ok({ ...fixture("read-manager-after"), events: [{ id: "both", at: new Date().toISOString(),
      type: "owner", text: "Merge it, and the other one too" }] }) });
    v.source.read("manager", asyncCx());
    await idle();
  },
  async "follow-at-end"(v) { await arrive(v, { end: true }); },
  async "follow-scrolled-up"(v) { await arrive(v); },
  async "follow-pill"(v) { await arrive(v, { pill: true }); },
  async "follow-scrolled-back"(v) { await arrive(v); v.scroll.at = { y: 1490, view: 500, content: 2000 }; },
  async "follow-say"(v) { await arrive(v); type(v, "Merge it"); await press(v, "chat-send"); },
  async reset(v) {
    world.cli = fixtureCli({ read: (args) => ok(fixture(args.includes("--after") ? "read-manager-reset" : "read-manager")) });
    v.source.read("manager", asyncCx());
    await idle();
  },
  async say(v) { type(v, "Merge it\tplease"); await press(v, "chat-send"); },
  async "say-twice"(v) { type(v, "Merge it"); await press(v, "chat-send", 2); },
  async "say-enter"(v) { type(v, "Merge it"); oneCall((cx) => v.input.handlers.submit({}, cx)); await idle(); },
  // Shift+Enter: a new line, nothing sent; Enter then sends both lines.
  async "say-shift-enter"(v) {
    edit(v, "Merge it");
    oneCall((cx) => v.input.handlers.submit({ shift: true }, cx));
    edit(v, `${v.input.value()}please`);
    oneCall((cx) => v.input.handlers.submit({}, cx));
    await idle();
  },
  // A textarea that puts Enter's newline in itself, before it reports the key: it isn't sent.
  async "say-enter-own-newline"(v) {
    edit(v, "Merge it");
    edit(v, "Merge it\n");
    oneCall((cx) => v.input.handlers.submit({}, cx));
    await idle();
  },
  async "say-refused"(v) { type(v, "Merge it"); await press(v, "chat-send"); },
  async "say-no-token"(v) { type(v, "Merge it"); await press(v, "chat-send"); },
  async "answer-no-token"(v) { await press(v, "b-e-3-6-o-0"); },
  async answer(v) { await press(v, "b-e-3-6-o-0"); },
  async "answer-action"(v) { await press(v, "b-e-3-6-o-0"); await press(v, "b-e-3-6-o-0"); },
  async "not-running"(v) { await press(v, "thread-blog"); type(v, "hello"); await press(v, "chat-send"); },
  async blocked(v) { await press(v, "thread-shop"); await press(v, "chat-open-terminal"); },
  async panel(v) { await press(v, "chat-team"); },
  async "work"(v) {
    await press(v, "chat-team");
    await press(v, "work-123456789");
    await press(v, "chat-team");
    world.cli = fixtureCli({ traffic: { available: false, work: [{ ...v.source.work[0], seq: "2" }] } });
    await press(v, "chat-team");
  },
  async "say-race"(v) {
    world.cli = fixtureCli({ say: () => {
      v.source.readOf("manager").timeline.add([{ id: "fast", type: "owner", text: "Fast turn", at: new Date().toISOString() }]);
      return ok({ sent: true });
    } });
    type(v, "Fast turn");
    await press(v, "chat-send");
  },
  async "traffic-off"(v) { await press(v, "chat-team"); },
  async inbox(v) { await press(v, "chat-team"); await press(v, "inbox-blog-3"); },
  async "focus-return"(v) {
    const chat = { space: "s1", tab: "chat", pane: "p1" };
    const terminal = { space: "s1", tab: "terminal", pane: "p2" };
    world.spaces = [{ id: "s1", tabs: [{ id: "chat", name: "Chat · worker" }] }];
    world.panes = [{ pane: "p1", tab: "chat", mod: "chat", focused: true }];
    let focus = 0;
    v.input.focus = () => { focus++; };
    world.focused = chat;
    draw(v);
    await tick();
    const initial = focus;
    world.focused = terminal;
    oneCall((cx) => v.input.handlers.blur({}, cx));
    await tick();
    const whileAway = focus;
    world.focused = chat;
    draw(v);
    await tick();
    const returned = focus;
    oneCall((cx) => v.input.handlers.blur({}, cx));
    await tick();
    draw(v);
    await tick();
    world.mid = { initial, whileAway, returned, insideChat: focus };
  },
  "type-to-composer"(v) {
    type(v, "two words");
    v.input.set_selected_range({ start: 4, end: 9 });
    let focus = 0, handled = 0;
    v.input.focus = () => { focus++; v.input.handlers.focus(); };
    const handler = find(draw(v), "chat").on.on_key_down;
    const key = (key_char, modifiers = {}) => handler({ key_char, modifiers }, {
      stop_propagation: () => { handled++; },
    });
    key("c", { control: true });
    key("x", { platform: true });
    key("t", { alt: true });
    key("f", { function: true });
    key(undefined);
    key("\n");
    key("É", { shift: true });
    key("b");   // Now the native composer owns the key.
    world.mid = { focus, handled };
  },
  "selection-press"(v) {
    const stoppedByChat = () => {
      const ancestors = [];
      if (!find(draw(v), "b-e-3-0", ancestors)) throw new Error("no reply Markdown");
      let stopped = false;
      const cx = { stop_propagation: () => { stopped = true; } };
      for (const node of ancestors) {
        node.on.on_mouse_down?.({ button: "left" }, cx);
        if (stopped) return true;
      }
      return false;
    };
    const docked = stoppedByChat();
    v.overlay = "preview";
    world.mid = { docked, floating: stoppedByChat() };
  },
  async "link-actions"(v) {
    const url = "https://example.test/docs?name=two%20words&mode=copy#section";
    const text = `See [the guide](${url}).`;
    const reply = v.theirs({ id: "guide", status: "done", at: 0, text, blocks: [{ type: "md", text }] }, {});
    const link = find(reply, "b-guide-0");
    const activate = () => oneCall((cx) => link.on.on_link_click(url, cx));
    const showMenu = () => {
      const overlay = activate();
      world.props = { ...world.overlays.at(-1).props, overlay };
      const popup = new v.constructor();
      popup.init(world.props, asyncCx());
      return popup;
    };
    await press(showMenu(), "chat-copy-link");
    const copied = world.clipboard;
    await press(showMenu(), "chat-open-link");
    const opened = world.openedUrl;
    const message = find(reply, "copy-guide");
    oneCall((cx) => message.on.on_click({}, cx));
    world.mid = { copied, opened, fullMessage: world.clipboard, closed: world.closed, popup: world.overlays[0] };
  },
  async "file-folder"(v) { await press(v, "b-e-3-5-folder"); await press(v, "b-e-3-5-copy"); },
  // The shown tab t1 holds this chat (p1) and a viewer (p2); tab t2 has its own chat and viewer, focused.
  async "file-view"(v) {
    world.focused = { space: "s1", tab: "t1", pane: "p1" };
    world.panes = [{ pane: "p1", tab: "t1", mod: "chat", focused: false }, { pane: "p2", tab: "t1", mod: "doc", focused: false },
      { pane: "p3", tab: "t2", mod: "chat", focused: true }, { pane: "p4", tab: "t2", mod: "doc", focused: false }];
    await press(v, "b-e-3-5-view"); await press(v, "b-e-3-5-name"); await press(v, "b-e-3-6-file");
  },
  // A sent message the agent never took in: "receipt unconfirmed" once it has waited too long, then Resend
  // types it in again (a new waiting row) or the x dismisses it.
  async "say-lost"(v) { await lostRow(v); await press(v, drawn(draw(v)).ids.find((i) => i.startsWith("resend-"))); },
  async "say-lost-dismiss"(v) { await lostRow(v); await press(v, drawn(draw(v)).ids.find((i) => i.startsWith("dismiss-"))); },
  // A new session: what was sent to the old one is "receipt unconfirmed" at once.
  async "say-restart"(v) {
    type(v, "Merge it");
    await press(v, "chat-send");
    world.cli = fixtureCli({ read: () => ok(fixture("read-manager-reset")) });
    v.source.read("manager", asyncCx());
    await idle();
  },
  // A slash command sent: recorded as a command notice, not the owner's words, which settles it.
  async "say-command"(v) {
    type(v, "/model");
    await press(v, "chat-send");
    world.cli = fixtureCli({ read: () => ok({ ...fixture("read-manager-after"), events: [{ id: "cmd", at: new Date().toISOString(),
      type: "notice", kind: "command", text: "Ran /model", command: "/model" }] }) });
    v.source.read("manager", asyncCx());
    await idle();
  },
  // /clear sent: the session changes (what was waiting is "receipt unconfirmed" at once), and the new
  // conversation opens with the /clear notice, which settles it.
  async "say-clear"(v) {
    type(v, "Merge it");
    await press(v, "chat-send");
    type(v, "/clear");
    await press(v, "chat-send");
    world.cli = fixtureCli({ read: () => ok({ ...fixture("read-manager-reset"), events: [{ id: "clear", at: new Date().toISOString(),
      type: "notice", kind: "command", text: "Conversation cleared", command: "/clear" }] }) });
    v.source.read("manager", asyncCx());
    await idle();
  },
  // Keep the command in flight so an actual render observes the optimistic message before `say` returns.
  async "say-held"(v) {
    let release;
    world.cli = fixtureCli({ say: () => new Promise((resolve) => { release = () => resolve(ok({ sent: true })); }) });
    type(v, "Merge it");
    await press(v, "chat-send");
    const before = drawn(draw(v));
    const id = before.ids.find((i) => i.startsWith("msg-p-"));
    const input = v.input.value();
    await tick();
    const held = drawn(draw(v));
    world.mid = { before, held, id, input };
    release();
    await idle();
  },
  async "say-before-ack"(v) {
    let release;
    world.cli = fixtureCli({ say: () => new Promise((resolve) => { release = () => resolve(ok({ sent: true })); }),
      read: () => ok({ ...fixture("read-manager-after"), events: [{ id: "early", at: new Date().toISOString(),
        type: "owner", text: "Merge it" }] }) });
    type(v, "Merge it");
    await press(v, "chat-send");
    world.mid = { id: drawn(draw(v)).ids.find((i) => i.startsWith("msg-p-")) };
    v.source.read("manager", asyncCx());
    await idle();
    release();
    await idle();
    world.mid.count = v.source.rows().filter((row) => row.from === "you" && row.text === "Merge it").length;
  },
  async "say-refused-after-edit"(v) {
    let release;
    world.cli = fixtureCli({ say: () => new Promise((resolve) => {
      release = () => resolve(ok({ sent: false, reason: "the terminal exited" }));
    }) });
    type(v, "Merge it");
    await press(v, "chat-send");
    type(v, "Another draft");
    release();
    await idle();
  },
  // A thumbnail in an owner message: the image, large, in the same viewer beside the chat.
  async "image-view"(v) {
    world.focused = { space: "s1", tab: "t1", pane: "p1" };
    world.panes = [{ pane: "p1", tab: "t1", mod: "chat", focused: false }];
    world.cli = fixtureCli({ read: () => ok({ ...fixture("read-manager-after"),
      events: [{ id: "img", at: "", type: "owner", text: "Look\n/herdr/cache/chat/1-aa.png", images: 1 }] }) });
    v.source.read("manager", asyncCx());
    await idle();
    await press(v, "pic-e-img-0");
  },
  async off() {},
  async "no-home"() {},
  async "old-cli"() {},
  async demo(v) {
    await press(v, "chat-suggest-6");          // Show me everything
    await tick(40);
    await press(v, "b-2-8-o-0");               // the decision card's first option
    await tick(40);
  },
  async docked(v) { await press(v, "chat-terminal"); },
  // The chat face of its space's view (core/herdr/space-view): no header of its own (the row over it has
  // the switch and the team button), a press of that team button opens its panel, and a file goes in
  // the view's viewer.
  async face(v) {
    (world.shared ??= {})["space-view.team"] = { thread: "shop", n: 1 };
    draw(v);
    await idle();
  },
  async "face-file"(v) {
    world.focused = { space: "s1", tab: "t1", pane: "p1" };
    world.panes = [{ pane: "p1", tab: "t1", terminal: "t2b4", focused: true }];
    await press(v, "b-e-3-5-view"); await press(v, "b-e-3-6-file");
  },
  async "docked-other"(v) { oneCall((cx) => v.source.select("manager", cx)); await idle(); },
  // Voice ([chat] voice on): shown as recording at once, the words so far beside the clock; the
  // check ends it and the rest streams into the box.
  async voice(v) {
    type(v, "About the invoice:");
    adopt(oneCall((cx) => v.source.startVoice(cx)), "press");
    const pressed = drawn(draw(v)).texts.filter((x) => x.startsWith("Recording"));
    await idle();
    world.mid = { pressed, recording: drawn(draw(v)).texts.filter((x) => x.startsWith("Recording") || x.startsWith("…")) };
    await press(v, "voice-done");
  },
  async "voice-send"(v) { await press(v, "chat-mic"); await press(v, "voice-done"); },
  // Ctrl+I starts and ends it; Esc discards one.
  async "voice-keys"(v) {
    const key = async (name) => { oneCall((cx) => v.action(name, cx)); await idle(); };
    await key("voice");
    await key("voice");
    await key("voice");
    await key("escape");
  },
  // Ended before the helper answered the press: it stops once it records.
  async "voice-early"(v) {
    adopt(oneCall((cx) => v.action("voice", cx)), "voice");
    oneCall((cx) => v.action("voice", cx));
    await idle();
  },
  async "voice-refused"(v) { await press(v, "chat-mic"); },
  async "voice-failed"(v) { await press(v, "chat-mic"); await press(v, "voice-done"); },
  // Read-aloud on: what was there is not read; a new reply is, once it has settled.
  async "read-aloud"(v) {
    globalThis.localStorage = { store: {}, getItem(k) { return this.store[k] ?? null; }, setItem(k, x) { this.store[k] = x; } };
    await press(v, "chat-read-aloud");
    world.mid = { stored: localStorage.getItem("chat.readAloud"), on: v.source.readAloud() };
    await tick();
    v.source.read("manager", asyncCx());
    await idle();
    await tick();
  },
  async real() {},
  async "real-agent-team"(v) {
    await press(v, "chat-team");
    await press(v, "team-t3");
  },
  async "real-agent-send"(v) {
    await press(v, "chat-terminal");
    type(v, "Keep reviewing");
    await press(v, "chat-send");
  },
  async "real-shop"(v) { await press(v, "thread-shop"); },
  // The Manager shows its item in a reply: its card is drawn there, so the first option is that one's.
  async "real-answer"(v) {
    const id = drawn(draw(v)).ids.find((i) => /^b-.*-o-0$/.test(i));
    if (!id) throw new Error("no shown card to answer");
    await press(v, id);
  },
  async "real-relay"(v) {      // a relayed prompt's card: its call is read and drawn, then Allow is clicked
    const card = v.source.cards().find((c) => c.relay);
    if (!card?.call) throw new Error("the prompt's call wasn't read");
    await press(v, `card-${card.id}-o-0`);
  },
  // An image pasted (Ctrl+V found no text) and one dropped, then sent with no words; the record then
  // has the message as Claude Code keeps a pasted image: "[Image #1]" and a count.
  async "say-image"(v) {
    oneCall((cx) => v.input.handlers.paste_other({}, cx));
    await idle();
    const composer = find(draw(v), "chat-attachments");
    if (!composer) throw new Error("no attachment shown");
    adopt(oneCall((cx) => v.source.dropImages(["/pics/a.txt"], cx)), "drop a text file");
    await idle();
    adopt(oneCall((cx) => v.source.dropImages(["/pics/b.jpg"], cx)), "drop an image");
    await idle();
    await press(v, "chat-unattach-1");
    await press(v, "chat-send");
    world.cli = fixtureCli({ read: () => ok({ ...fixture("read-manager-after"),
      events: [{ id: "img", at: "", type: "owner", text: "[Image #1]", images: 1 }] }) });
    v.source.read("manager", asyncCx());
    await idle();
  },
  // The composer's list: "/" opens it with the thread's commands and skills (asked of `slash`), typing
  // filters it, the keys move and complete, Enter completes then sends, Esc closes it, a click
  // completes, and a name it doesn't know is sent as typed.
  async "pick-open"(v) { edit(v, "/"); await idle(); },
  async "pick-filter"(v) { edit(v, "/"); await idle(); edit(v, "/re"); },
  async "pick-keys"(v) {
    edit(v, "/"); await idle();
    for (const k of ["down", "down", "up", "down"]) oneCall((cx) => v.pickKey(k, cx));
    world.mid = { ids: drawn(draw(v)).ids.filter((i) => i.startsWith("pick-")) };
    oneCall((cx) => v.pickKey("complete", cx));
    await idle();
  },
  async "pick-wrap"(v) { edit(v, "/"); await idle(); oneCall((cx) => v.pickKey("up", cx)); oneCall((cx) => v.pickKey("complete", cx)); },
  async "pick-enter"(v) {
    edit(v, "/"); await idle(); edit(v, "/cl");
    oneCall((cx) => v.input.handlers.submit({}, cx)); await idle();
    world.mid = { input: v.input.value(), calls: world.calls.length };
    oneCall((cx) => v.input.handlers.submit({}, cx)); await idle();
  },
  async "pick-esc"(v) {
    edit(v, "/"); await idle(); edit(v, "/r");
    oneCall((cx) => v.pickKey("close", cx));
    world.mid = { ids: drawn(draw(v)).ids.filter((i) => i.startsWith("pick-") || i === "chat-picker") };
    edit(v, "/re");
  },
  async "pick-click"(v) { edit(v, "/"); await idle(); await press(v, "pick-/compact"); },
  async "pick-unknown"(v) {
    edit(v, "/"); await idle(); edit(v, "/nosuch");
    oneCall((cx) => v.input.handlers.submit({}, cx)); await idle();
  },
  async "pick-stopped"(v) { await press(v, "thread-blog"); edit(v, "/"); await idle(); },
  async team() {},
  async "team-open"(v) { await press(v, "agent-text-e-2"); },
  async cards() {},
  async "cards-open"(v) { await press(v, "agent-text-e-2"); await press(v, "more-e-4"); },
  async "cards-fold"(v) { await press(v, "agent-text-e-2", 2); await press(v, "more-e-4", 2); },
  async notices() {},
  async "notices-open"(v) { await press(v, "notice-e-1"); },
  async "real-say"(v) { await press(v, "thread-shop"); type(v, "Ship it\u0007 today"); await press(v, "chat-send"); },
};

// A relayed Claude Code prompt and a pi permission request, as `read` gives their cards and
// attention.py list their items; the agent also placed the prompt in its reply with `show`.
const PROMPT = { id: "manager.permission-abcde", kind: "approve", initiative: "", title: "Allow Bash: Tidy the build folder",
  about: "Claude Code in the manager stopped at a permission prompt and asks you.",
  decide: "Let it run exactly the call below, once?", recommendation: "", options: ["Allow", "Deny"], questions: [] };
const PI_REQUEST = { id: "shop.policy-r1", kind: "approve", initiative: "shop", title: "shop: an agent wants to push",
  about: "It needs this to continue.", decide: "Allow this action once?", recommendation: "",
  options: ["Allow once", "Not yet"], questions: [] };
const RELAY_READ = { ...fixture("read-shop"), thread: "manager",
  events: [{ id: "1", at: "", type: "assistant", text: "Please allow it: it only tidies up." },
    { id: "2", at: "", type: "blocks", call: "c1", blocks: [{ type: "attention", id: PROMPT.id }] }],
  attention: [{ ...PROMPT, relay: true, panel_only: true }, { ...PI_REQUEST, relay: false, panel_only: true }] };
// What `attention.py show` gives for each: the call is in the body, fenced, exactly.
const SHOWN = {
  [PROMPT.id]: { ...PROMPT, relay: { request_id: "abcde", pid: 7 }, updated: "",
    body: "**Bash**: Tidy the build folder\n\n```\nrm -rf build\n```" },
  [PI_REQUEST.id]: { ...PI_REQUEST, policy_request: { id: "r1", call: "c" }, updated: "",
    body: "## Details\n\n```\n{\"tool\": \"bash\", \"input\": {\"command\": \"git push origin main\"}}\n```" },
};
const RELAY_LIST = { ...fixture("attention-list"), items: [{ ...PROMPT, role: "manager", relay: { request_id: "abcde", pid: 7 } },
  { ...PI_REQUEST, role: "initiative-manager", policy_request: { id: "r1", call: "c" } }] };
// A `send` and a `show` the hub refused: neither reached anyone.
const REFUSED_READ = { ...fixture("read-shop"), thread: "manager",
  events: [{ id: "1", at: "", type: "hub_out", call: "c1", to: "t9", kind: "task", title: "Draft the launch post" },
    { id: "2", at: "", type: "step_result", call: "c1", status: "error", why: "" },
    { id: "3", at: "", type: "assistant", text: "Here it is." },
    { id: "4", at: "", type: "blocks", call: "c2", blocks: [{ type: "md", text: "MARKER-NOT-SHOWN" }] },
    { id: "5", at: "", type: "step_result", call: "c2", status: "error", why: "" },
    { id: "6", at: "", type: "hub_out", call: "c3", to: "t3a1", kind: "task", title: "Check the prices" },
    { id: "7", at: "", type: "step_result", call: "c3", status: "ok", why: "" }] };

// Cards at their raise time, oldest first as `read` gives them: one raised before the first row, one
// during the first reply (after that reply), one after the last row, one from an earlier year, and
// one with no time (last). The times are local, as the Attention queue writes them.
const ITEM = { kind: "decide", initiative: "shop", about: "", decide: "", recommendation: "", file: "",
  options: ["Yes", "No"], questions: [], relay: false, panel_only: false };
// An error item: something to do, nothing to choose. Its card offers Done and Dismiss.
const ERROR_ITEM = { ...ITEM, id: "shop.hub", kind: "error", title: "shop: reconnect its hub", options: [], questions: [] };
const ERROR_REPLIES = { "attention show": { ...ERROR_ITEM, body: "", preview: {} },
  read: () => ok({ ...fixture("read-shop"), thread: "manager", events: [], attention: [ERROR_ITEM] }) };
const ORDER_READ = { ...fixture("read-shop"), thread: "manager",
  events: [{ id: "1", at: "2026-12-16T10:00:00", type: "owner", text: "Plan the week" },
    { id: "2", at: "2026-12-16T10:05:00", type: "assistant", text: "Raising the launch date." },
    { id: "3", at: "2026-12-16T10:06:00", type: "assistant", text: "Done: it is in Attention." },
    { id: "4", at: "2026-12-16T11:00:00", type: "owner", text: "And the blog?" },
    { id: "5", at: "2026-12-16T11:01:00", type: "assistant", text: "Asked too." }],
  attention: [
    { ...ITEM, id: "shop.old", title: "Old question", created: "2025-03-01T09:30:00", updated: "2025-03-01T09:30:00" },
    { ...ITEM, id: "shop.early", title: "Early question", created: "2026-12-16T09:00:00", updated: "2026-12-16T11:30:00" },
    { ...ITEM, id: "shop.launch", title: "Launch date", created: "2026-12-16T10:05:30", updated: "2026-12-16T10:05:30" },
    { ...ITEM, id: "shop.blog", title: "Blog post", created: "2026-12-16T12:00:00", updated: "2026-12-16T12:00:00" },
    { ...ITEM, id: "shop.untimed", title: "No time", created: "", updated: "" }] };

// Claude Code's own team messages (not the hub's), as `read` gives them: one in, a session's folded
// "finished", a SendMessage out and a session started with the Agent tool, whose call failed.
const TEAM_READ = { ...fixture("read-shop"), thread: "manager",
  events: [{ id: "1", at: "", type: "hub_in", via: "team", from: "chat-polish", kind: "message",
    title: "Item 1 done", body: "Rows fade in now." },
  { id: "2", at: "", type: "hub_in", via: "team", from: "chat-polish", kind: "finished", title: "All done here",
    body: "All done here\nMARKER-FOLDED", fold: true },
  { id: "3", at: "", type: "hub_out", via: "team", call: "c1", to: "chat-polish", kind: "message", title: "Go on item 2" },
  { id: "4", at: "", type: "hub_out", via: "team", call: "c2", to: "pdf-viewer", kind: "started", title: "Build a viewer" },
  { id: "5", at: "", type: "step_result", call: "c2", status: "error", why: "" }] };

// Hub messages as cards, both ways, short and long: a short task out, a long brief out, a short
// report in, a long escalation in, and a refused question out. A long one shows its first lines
// until it is opened (its card, or Show all).
const LONG = (word) => Array.from({ length: 8 }, (_, n) => `${word} line ${n + 1}.`).join("\n");
const CARDS_READ = { ...fixture("read-shop"), thread: "manager",
  events: [{ id: "1", at: "", type: "hub_out", call: "c1", to: "t3a1", kind: "task", title: "Draft the launch post",
    body: "Two paragraphs." },
  { id: "2", at: "", type: "hub_out", call: "c2", to: "t9", kind: "ticket", title: "Fix the checkout", body: LONG("Brief") },
  { id: "3", at: "", type: "hub_in", from: "t3a1", kind: "report", title: "Draft done", body: "It is in /srv/blog/post.md." },
  { id: "4", at: "", type: "hub_in", from: "t9", kind: "escalation", title: "Prices look wrong", body: LONG("Detail") },
  { id: "5", at: "", type: "hub_out", call: "c3", to: "t9", kind: "question", title: "Which supplier?", body: "" },
  { id: "6", at: "", type: "step_result", call: "c3", status: "error", why: "" }] };

// The voice helper behind `chat.py voice`, as the window sees it: `wait` is held until the state
// changes (as the CLI holds it), words come while recording, and the rest after the stop.
const PYTHON = "/opt/py/bin/python3";
const VOICE_ON = { ...fixture("version"), voice: { enabled: true, send: false, python: PYTHON } };
const VOICE_CLI = ({ heard = "send it on Friday", send = false, error = "", noStart = "" } = {}) => {
  let version = 0, phase = "idle", text = "", waiters = [];
  const state = () => ({ version, run: 1, phase, text, error: phase === "error" ? error : "", seconds: 2.5,
    latency_ms: 640, max_seconds: 180, send });
  const change = (to, words) => {
    phase = to; text = words; version++;
    for (const f of waiters.splice(0)) f();
  };
  const after = (fn) => setTimeout(fn, 0);
  return {
    version: { ...VOICE_ON, voice: { ...VOICE_ON.voice, send } },
    voice: (args) => {
      const act = args[1];
      if (act === "serve") return ok({ ready: true });
      if (act === "start") {
        if (noStart) return refused({ error: noStart });
        change("recording", "");
        after(() => change("recording", "send it"));
        return ok(state());
      }
      if (act === "stop") {
        change("transcribing", "send it on");
        after(() => (error ? change("error", "") : change("done", heard)));
        return ok(state());
      }
      if (act === "wait") {
        const seen = Number(args.find((a) => a.startsWith("--after="))?.slice(8));
        return version > seen ? ok(state()) : new Promise((resolve) => waiters.push(() => resolve(ok(state()))));
      }
      if (act === "cancel") { change("idle", ""); return ok({ cancelled: true }); }
      if (act === "hush") return ok({ stopped: 0 });
      return ok({ spoken: true, whole: true });
    },
  };
};

// Lines the harness wrote into the conversation, as `read` gives them: a background command that
// ended (its details folded), a terminal that exited, an interruption, beside a compaction.
const NOTICES_READ = { ...fixture("read-shop"), thread: "manager",
  events: [{ id: "1", at: "", type: "notice", kind: "task", text: "Background command finished: Apply the fix (exit 0)",
    detail: "Status: completed\nTask: b1x\nOutput file: /srv/tasks/b1x.output" },
  { id: "2", at: "", type: "notice", kind: "terminal", text: "Terminal t7 exited (exit 0)" },
  { id: "3", at: "", type: "notice", kind: "interrupt", text: "Interrupted" },
  { id: "4", at: "", type: "notice", text: "The conversation was compacted." }] };

const SETUP = {
  voice: { replies: VOICE_CLI() },
  "voice-send": { replies: VOICE_CLI({ send: true }) },
  "voice-keys": { replies: VOICE_CLI() },
  "voice-early": { replies: VOICE_CLI() },
  "voice-refused": { replies: VOICE_CLI({ noStart:
    "no recorder is installed: install pulseaudio-utils (parecord), alsa-utils (arecord), ffmpeg or pipewire (pw-record)" }) },
  "voice-failed": { replies: VOICE_CLI({ error: "OpenAI's API is down (HTTP 503): try again in a moment" }) },
  "read-aloud": { replies: VOICE_CLI() },
  team: { replies: { read: () => ok(TEAM_READ) } },
  notices: { replies: { read: () => ok(NOTICES_READ) } },
  cards: { replies: { read: () => ok(CARDS_READ) } },
  "cards-open": { replies: { read: () => ok(CARDS_READ) } },
  "cards-fold": { replies: { read: () => ok(CARDS_READ) } },
  "notices-open": { replies: { read: () => ok(NOTICES_READ) } },
  hidden: { readToken: false, replies: { read: () => ok({ ...fixture("read-shop"), thread: "manager", detail: "none", session: "", cursor: "",
    folder: "", events: [], attention: [] }) } },
  relay: { replies: { read: () => ok(RELAY_READ), "attention list": RELAY_LIST, "attention show": (args) => ok(SHOWN[args[1]]) } },
  "relay-allow": { replies: { read: () => ok(RELAY_READ), "attention list": RELAY_LIST, "attention show": (args) => ok(SHOWN[args[1]]) } },
  "relay-deny": { replies: { read: () => ok(RELAY_READ), "attention list": RELAY_LIST, "attention show": (args) => ok(SHOWN[args[1]]) } },
  "relay-changed": { replies: { read: () => ok(RELAY_READ), "attention list": RELAY_LIST, "attention show": (args) => ok(SHOWN[args[1]]) } },
  "answer-relay-twice": { replies: { "attention show": { ...fixture("show-shop-12"), relay: { request_id: "abcde", pid: 7 },
    body: "**Bash**: Merge it\n\n```\ngh pr merge 12\n```" } } },
  "answer-questions": { replies: { "attention show": { id: "blog-3", kind: "question", initiative: "blog",
    title: "When does the post go out?", options: [], questions: [{ id: "q1", text: "Which day?", options: ["Monday", "Tuesday"],
    free: false }], body: "", preview: {} } } },
  "answer-words": { replies: { "attention show": { ...ITEM, id: "shop.words", title: "When is the launch?", options: [],
    questions: [], body: "", preview: {} }, read: () => ok({ ...fixture("read-shop"), thread: "manager", events: [],
    attention: [{ ...ITEM, id: "shop.words", title: "When is the launch?", options: [], questions: [] }] }) } },
  "card-keys": { replies: { "attention show": { ...ITEM, id: "shop.words", title: "When is the launch?", options: [],
    questions: [], body: "", preview: {} }, read: () => ok({ ...fixture("read-shop"), thread: "manager", events: [],
    attention: [{ ...ITEM, id: "shop.words", title: "When is the launch?", options: [], questions: [] }] }) } },
  "answer-words-empty": { replies: { read: () => ok({ ...fixture("read-shop"), thread: "manager", events: [],
    attention: [{ ...ITEM, id: "shop.words", title: "When is the launch?", options: [], questions: [] }] }) } },
  "answer-done": { replies: ERROR_REPLIES },
  "answer-dismiss": { replies: ERROR_REPLIES },
  refused: { replies: { read: () => ok(REFUSED_READ) } },
  "card-order": { replies: { read: () => ok(ORDER_READ) } },
  "answer-relay": { replies: { "attention show": { ...fixture("show-shop-12"), relay: { request_id: "abcde", pid: 7 } } } },
  "answer-policy": { replies: { "attention show": { ...fixture("show-shop-12"), policy_request: { id: "r1", call: "c" } } } },
  "say-refused": { replies: { say: () => refused({ sent: false,
    reason: "the owner has an unfinished draft in that terminal: nothing was typed" }) } },
  "answer-action": { replies: { "attention show": { ...fixture("show-shop-12"), action: { command: "gh pr merge 7\ngh pr view 7" },
    action_revision: "rev-1", approves: "Merge it", grant_minutes: 30 } } },
  work: { replies: { traffic: { available: false, work: [{ seq: "1", id: "123456789", initiative: "shop",
    reporter: "t2", state: "waiting", summary: "Build queued", next_step: "CI will wake me",
    at: "2026-12-01T11:03:00+00:00" }] } } },
  "traffic-off": { replies: { traffic: { available: false, reason: "this home has no bus log", cursor: 0, messages: [] } } },
  off: { replies: { version: { version: 6, enabled: false } } },
  "old-cli": { replies: { version: { version: 2, enabled: true } } },
  demo: { props: { source: "demo" } },
  docked: { props: { thread: "shop" } },
  "focus-return": { props: { thread: "shop", dockTab: "Chat · worker", dockSpace: "s1" } },
  face: { props: { thread: "shop", face: true } },
  "face-file": { props: { thread: "manager", face: true } },
  "docked-other": { props: { thread: "shop" } },
  "say-no-token": { token: false, replies: { say: (args) => (args.some((a) => a.startsWith("--panel-token"))
    ? ok({ sent: true }) : refused({ sent: false, reason: "only the owner's window may type into a terminal: no panel token" })) } },
  "answer-no-token": { token: false },
  "team-open": { replies: { read: () => ok(TEAM_READ) } },
  "say-image": { replies: { image: (args) => ok(args[1] === "clip"
    ? { path: "/herdr/cache/chat/1-aa.png", image: "cache/chat/1-aa.png" }
    : { path: "/herdr/cache/chat/2-bb.jpg", image: "cache/chat/2-bb.jpg" }) } },
};

const [name, herdrHome, thread] = process.argv.slice(2);
if (name === "tour") {
  const { default: Tour } = await import(new URL("core/demo/herdr/tour/main.js", ROOT).href);
  const tour = new Tour();
  tour.init({}, asyncCx());
  await idle();
  const before = { runs: world.runs.length, calls: world.calls.length };
  await press(tour, "tour-chat");
  console.log(JSON.stringify({ overlays: world.overlays, runs: world.runs.slice(before.runs),
    calls: world.calls.slice(before.calls), errors }));
  process.exit(0);
}
if (!SCENARIOS[name]) {
  console.error(`scenarios: ${Object.keys(SCENARIOS).join(", ")}`);
  process.exit(2);
}
if (name.startsWith("real")) world.real = { herdr: herdrHome };
const setup = SETUP[name] || {};
const view = await start({ ...setup, ...(thread ? { props: { thread } } : {}), linked: name !== "no-home" });
const before = world.calls.length;
await SCENARIOS[name](view);
const out = drawn(draw(view));
console.log(JSON.stringify({
  ...out,
  setup: world.calls.slice(0, before),
  calls: world.calls.slice(before),
  piped: world.piped,
  runs: world.runs,
  watched: world.watched,
  bindings: world.bindings,
  clipboard: world.clipboard ?? null,
  problem: view.source.problem,
  note: view.source.note ?? null,
  input: view.input.value(),
  selection: view.input.selected_range(),
  rows: view.source.rows().length,
  selected: view.source.selected ?? null,
  scrolled: view.scroll.scrolled,
  mid: world.mid ?? null,
  timeouts: world.timeouts,
  interpreters: world.interpreters,
  errors,
}));
