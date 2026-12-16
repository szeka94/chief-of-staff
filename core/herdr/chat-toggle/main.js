// Chat or terminal: in the shown space, switch between its chat tab and its agent's own terminal tab
// (the manager's or an initiative manager's), the same way in every thread's space. It opens as an
// overlay (`mod.open chat-toggle`: Ctrl ` in the owner's keys.json, or the command palette), does the
// switch and closes itself at once; nothing is drawn.
//
//   on the chat tab           → the agent's tab (Herdr brings a settled tab back when it is shown)
//   on any other tab          → the chat tab; when the tab left is the agent's, it is settled again
//                               (tab.settle: tab.next/prev and ctrl-<n> skip it; the tab strip of the
//                               shipped layouts still lists it, so a click on "chat" is the way back too)
//
// Docked as a pane ([chat] dock = "pane", core/lib/chat/dock.py) the chat and the terminal share the
// agent's tab: the switch zooms one pane or the other (pane.zoom), and from another tab of the space it
// selects the agent's tab with its chat in front.
//
// The chat's own header button (chat/main.js `chat-terminal`) is the click from the chat side. Which
// tabs these are comes from Herdr and the thread list (core/bin/chat.py threads --json, in the home
// Herdr's cos-home file names), never from fixed ids: the chat tab is the one whose pane is the chat
// mod (core/lib/chat/dock.py), the agent's tab is its thread's tab_id. A space with no thread or no
// chat tab says so in a toast and changes nothing.
import { View, div } from "gpui-kit";
import { props, closeOverlay, checking, exec, appHome, readTextFile, spaces, panes, run, notify } from "herdr";

const CHAT_MOD = "chat";     // the chat mod's folder name (core/lib/chat/dock.py MOD)
const CHAT_TAB = "chat";     // the chat tab's name (core/lib/chat/dock.py TAB), when no pane says it

async function threads() {
  const pointer = await readTextFile(`${appHome()}/cos-home`);
  const home = (pointer || "").replace(/\r?\n$/, "");
  if (!home.startsWith("/")) throw new Error("no chief-of-staff home is linked to this Herdr (cos-home)");
  const r = await exec("python3", [`${home}/core/bin/chat.py`, "--home", home, "threads", "--json"], { timeout: 20000 });
  let out = null;
  try { out = JSON.parse(r.stdout); } catch { /* the reason is on stderr */ }
  if (r.code !== 0 || !out) throw new Error(out?.error || r.stderr.trim().split("\n").pop() || `exit ${r.code}`);
  return Array.isArray(out.threads) ? out.threads : [];
}

// What to do in the shown space: {select?, zoom?, settle?} or {problem}. `all` is every pane (panes()).
export function plan(space, list, all) {
  if (!space) return { problem: "No space is shown." };
  const ids = new Set(space.tabs.map((tb) => tb.id));
  const shown = space.tabs.find((tb) => tb.active);
  const th = list.find((x) => x.tab_id && ids.has(x.tab_id)) || list.find((x) => x.space === space.name);
  const agentTab = th?.running && th.tab_id && ids.has(th.tab_id) ? th.tab_id : null;
  // Docked as a pane ([chat] dock = "pane"): the chat and the terminal share the agent's tab, one
  // of them zoomed over the other. Elsewhere in the space, the agent's tab with its chat in front.
  const here = agentTab ? all.filter((p) => p.tab === agentTab) : [];
  const chatPane = here.find((p) => p.mod === CHAT_MOD);
  if (chatPane) {
    if (!shown || shown.id !== agentTab) return { select: agentTab, zoom: chatPane.zoomed ? null : chatPane.pane };
    const term = here.find((p) => p.terminal && p.terminal === th.agent) || here.find((p) => p.terminal);
    if (!term) return { problem: `${th.title} has no terminal in its tab.` };
    return { zoom: chatPane.zoomed ? term.pane : chatPane.pane };
  }
  const modPanes = all.filter((p) => p.mod);
  const chatTab = space.tabs.find((tb) => modPanes.some((p) => p.tab === tb.id && p.mod === CHAT_MOD))
    || space.tabs.find((tb) => tb.name === CHAT_TAB);
  if (shown && chatTab && shown.id === chatTab.id) {
    if (!agentTab) return { problem: th ? `${th.title} isn't running: there is no terminal to show.` : `${space.name} has no agent of its own.` };
    return { select: agentTab };
  }
  if (!chatTab) return { problem: `${space.name} has no chat tab.` };
  return { select: chatTab.id, settle: shown && shown.id === agentTab ? agentTab : null };
}

export default class ChatToggle extends View {
  init(_props, cx) {
    this.overlay = (props() || {}).overlay;
    if (checking()) return;
    cx.spawn(async () => {
      try {
        const step = plan(spaces().find((sp) => sp.active), await threads(), panes());
        if (step.problem) notify({ title: "Chat or terminal", body: step.problem, level: "info", timeout: 4000 });
        else {
          if (step.select) run("tab.select", { id: step.select });
          if (step.zoom) run("pane.zoom", { pane: step.zoom });
          if (step.settle) run("tab.settle", { id: step.settle });
        }
      } catch (e) {
        notify({ title: "Chat or terminal", body: String(e?.message ?? e), level: "error", timeout: 6000 });
      } finally {
        if (this.overlay) closeOverlay(this.overlay);
      }
    });
  }

  render() {
    return div().size(0);
  }
}
