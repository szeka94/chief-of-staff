import { randomUUID } from "node:crypto";
import { mkdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { isAbsolute, join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const CHANNEL = "notifications/claude/channel";
const READY = "claude/channel/ready";
const FOLLOW_UP = { triggerTurn: true, deliverAs: "followUp" } as const;

type Protocol = {
  connect(server: string): Promise<{
    request(method: string, params: Record<string, unknown>): Promise<unknown>;
    close(): void;
    watchNotifications(methods: string[], handler: (method: string, params: Record<string, unknown>) => void): {
      closed: Promise<unknown>;
    };
  }>;
  dispose(): void;
};

function saveSession(root: string, terminal: string, id: string) {
  const folder = join(root, "sessions");
  const temporary = join(folder, `.${terminal}-${randomUUID()}`);
  mkdirSync(folder, { recursive: true, mode: 0o700 });
  try {
    writeFileSync(temporary, id + "\n", { mode: 0o600, flag: "wx" });
    renameSync(temporary, join(folder, terminal));
  } finally {
    rmSync(temporary, { force: true });
  }
}

function channelText(content: string, meta: unknown): string {
  let attrs = 'source="cos"';
  if (meta && typeof meta === "object") {
    for (const [key, value] of Object.entries(meta)) {
      if (key !== "source" && /^[a-zA-Z_][\w.-]*$/.test(key) && typeof value === "string") {
        const escaped = value.replaceAll("&", "&amp;").replaceAll('"', "&quot;")
          .replaceAll("<", "&lt;").replaceAll(">", "&gt;");
        attrs += ` ${key}="${escaped}"`;
      }
    }
  }
  return `<channel ${attrs}>\n${content}\n</channel>`;
}

export default function (pi: ExtensionAPI) {
  let stopListening: (() => void) | undefined;
  pi.on("session_shutdown", () => stopListening?.());
  pi.on("session_start", async (_event, ctx) => {
    stopListening?.();
    stopListening = undefined;
    const nativeSession = ctx.sessionManager.getSessionId();
    const { COS_HUB_DIR, XDG_RUNTIME_DIR, XDG_STATE_HOME, HC_TERMINAL_ID } = process.env;
    if (HC_TERMINAL_ID && /^[A-Za-z0-9_-]+$/.test(HC_TERMINAL_ID)) {
      // Same location as instance.hub_dir().
      try {
        if (COS_HUB_DIR && !isAbsolute(COS_HUB_DIR)) throw new Error("COS_HUB_DIR must be an absolute path");
        const root = COS_HUB_DIR || join(XDG_RUNTIME_DIR || XDG_STATE_HOME || join(homedir(), ".local", "state"), "cos-hub");
        saveSession(root, HC_TERMINAL_ID, nativeSession);
      } catch (error) {
        console.error(`cos-bridge: writing the session id: ${error}`);
      }
    }

    const request = {
      version: 1,
      definition: { namespace: "claude", requests: [READY], streams: [], notifications: [CHANNEL] },
      result: undefined as Protocol | undefined,
      error: undefined as Error | undefined,
    };
    pi.events.emit("pi-mcp-adapter:protocol:v1", request);
    const protocol = request.result;
    if (!protocol) {
      console.error(`cos-bridge: ${request.error ?? "pi-mcp-adapter protocol extensions are unavailable"}`);
      return;
    }
    let stopped = false, reported = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    stopListening = () => {
      stopped = true;
      clearTimeout(retry);
      protocol.dispose();
    };
    const reconnect = () => {
      if (!stopped) retry = setTimeout(listen, 1000).unref();
    };
    async function listen() {
      let close: (() => void) | undefined;
      try {
        const session = await protocol.connect("cos");
        if (stopped) return;
        close = () => session.close();
        const watch = session.watchNotifications([CHANNEL], (_method, { content, meta }) => {
          if (typeof content !== "string") return;
          pi.sendMessage({ customType: "cos-channel", content: channelText(content, meta), display: true }, FOLLOW_UP);
        });
        // MCP initialization has already happened; only now can the hub start pushing.
        if (process.env.CLAUDE_CODE_SESSION_ID === undefined) await session.request(READY, { session: nativeSession });
        reported = false;
        void watch.closed.then(reconnect);
      } catch (error) {
        close?.();
        if (!stopped && !reported) console.error(`cos-bridge: listening to the hub: ${error}`);
        reported = true;
        reconnect();
      }
    }
    await listen();
  });
  pi.on("session_compact", () => {
    const content = process.env.COS_COMPACT_MESSAGE;
    if (content) pi.sendMessage({ customType: "cos-compact", content, display: true }, FOLLOW_UP);
  });
}
