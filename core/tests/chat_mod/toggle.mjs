// Runs the chat-toggle mod (core/herdr/chat-toggle/main.js) once per case under Node, with the stand-ins
// for Herdr's modules (hooks.mjs), and prints what it asked of Herdr as JSON (test_chat_toggle.py).
//
//   node toggle.mjs
//
// Each case is one space shown with its tabs, its panes and the thread list the CLI answers.
import { register } from "node:module";
import { world } from "./herdr.mjs";

register("./hooks.mjs", import.meta.url);
const { default: ChatToggle } = await import(new URL("../../herdr/chat-toggle/main.js", import.meta.url).href);

const MANAGER = { id: "manager", title: "Manager", space: "👑 manager", tab_id: "tb-mgr", agent: "t1", running: true };
const DOCKED = { id: "docked", title: "docked", space: "docked", tab_id: "tb-d-agent", agent: "t9", running: true };
const SHOP = { id: "shop", title: "shop", space: "shop", tab_id: "tb-shop-agent", agent: "t7", running: true };
const BLOG = { id: "blog", title: "blog", space: "blog", tab_id: "", running: false };

function space(name, shown, tabs) {
  return { id: `sp-${name}`, name, active: true,
    tabs: tabs.map(([id, tabName]) => ({ id, name: tabName, active: id === shown, settled: false })) };
}

const CASES = {
  "manager-chat": { space: space("👑 manager", "tb-chat", [["tb-mgr", "manager"], ["tb-chat", "chat"]]),
    panes: [{ pane: "p1", tab: "tb-chat", mod: "chat" }] },
  "manager-terminal": { space: space("👑 manager", "tb-mgr", [["tb-mgr", "manager"], ["tb-chat", "chat"]]),
    panes: [{ pane: "p1", tab: "tb-chat", mod: "chat" }] },
  // An initiative's space: its chat tab found by the chat mod's pane, whatever the tab is called.
  "initiative-chat": { space: space("shop", "tb-shop-talk", [["tb-shop-stack", "stack"], ["tb-shop-agent", "manager"], ["tb-shop-talk", "talk"]]),
    panes: [{ pane: "p2", tab: "tb-shop-talk", mod: "chat" }, { pane: "p3", tab: "tb-shop-stack", mod: "files" }] },
  "initiative-other-tab": { space: space("shop", "tb-shop-stack", [["tb-shop-stack", "stack"], ["tb-shop-agent", "manager"], ["tb-shop-talk", "talk"]]),
    panes: [{ pane: "p2", tab: "tb-shop-talk", mod: "chat" }] },
  "not-running": { space: space("blog", "tb-blog-chat", [["tb-blog-x", "manager"], ["tb-blog-chat", "chat"]]),
    panes: [{ pane: "p4", tab: "tb-blog-chat", mod: "chat" }] },
  "no-chat-tab": { space: space("blog", "tb-blog-x", [["tb-blog-x", "manager"]]), panes: [] },
  // Docked as a pane ([chat] dock = "pane"): one tab for the agent, the chat zoomed over its terminal.
  "pane-chat-shown": { space: space("docked", "tb-d-agent", [["tb-d-agent", "manager"], ["tb-d-stack", "stack"]]),
    panes: [{ pane: "pt9", tab: "tb-d-agent", terminal: "t9", zoomed: false },
      { pane: "pc", tab: "tb-d-agent", mod: "chat", zoomed: true }, { pane: "ps", tab: "tb-d-stack", terminal: "t10" }] },
  "pane-terminal-shown": { space: space("docked", "tb-d-agent", [["tb-d-agent", "manager"], ["tb-d-stack", "stack"]]),
    panes: [{ pane: "pt9", tab: "tb-d-agent", terminal: "t9", zoomed: true },
      { pane: "pc", tab: "tb-d-agent", mod: "chat", zoomed: false }, { pane: "ps", tab: "tb-d-stack", terminal: "t10" }] },
  "pane-other-tab": { space: space("docked", "tb-d-stack", [["tb-d-agent", "manager"], ["tb-d-stack", "stack"]]),
    panes: [{ pane: "pt9", tab: "tb-d-agent", terminal: "t9", zoomed: true },
      { pane: "pc", tab: "tb-d-agent", mod: "chat", zoomed: false }, { pane: "ps", tab: "tb-d-stack", terminal: "t10" }] },
};

const out = {};
for (const [name, c] of Object.entries(CASES)) {
  Object.assign(world, { spaces: [c.space], panes: c.panes, runs: [], notified: [], closed: [], calls: [],
    props: { overlay: "mod-chat-toggle" }, files: { "/herdr/cos-home": "/srv/cos-home\n" } });
  world.cli = (script, args) => (script === "chat.py" && args.includes("threads")
    ? { code: 0, stdout: JSON.stringify({ threads: [MANAGER, SHOP, BLOG, DOCKED] }), stderr: "" }
    : { code: 1, stdout: "", stderr: `unexpected ${script} ${args.join(" ")}` });
  const done = [];
  const cx = { notify() {}, spawn: (f) => { done.push(f(cx)); return { cancel() {}, is_done: () => false }; } };
  new ChatToggle().init({}, cx);
  await Promise.all(done);
  out[name] = { runs: world.runs, toasts: world.notified.map((n) => n.body), closed: world.closed, calls: world.calls };
}
console.log(JSON.stringify(out));
