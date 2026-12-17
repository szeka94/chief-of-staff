import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// The debug trace for a pi session (docs/DEBUGGING.md): each event goes to the script Claude Code's
// hooks call, in the same shape, so `cos logs` reads both. That script redacts and shortens; this
// file only passes on. Loaded only while the trace is on. Nothing waits for it, and it never fails
// the agent.
const TRACE = fileURLToPath(new URL("../bin/cos-trace.py", import.meta.url));
const TOOLS: Record<string, string> = {
  bash: "Bash", read: "Read", edit: "Edit", write: "Write", grep: "Grep", find: "Glob", ls: "LS",
};

function send(event: string, session: string, fields: Record<string, unknown>) {
  try {
    const child = spawn("python3", [TRACE, "hook", "--role", process.env.COS_ROLE || "agent"],
      { stdio: ["pipe", "ignore", "ignore"] });
    child.on("error", () => {});
    child.stdin.on("error", () => {});
    child.stdin.end(JSON.stringify({ hook_event_name: event, session_id: session, ...fields }));
    child.unref();
  } catch {
    // The trace is for looking back; the session goes on without it.
  }
}

function textOf(result: any): string {
  const content = Array.isArray(result?.content) ? result.content : [];
  return content.map((block: any) => (typeof block?.text === "string" ? block.text : "")).join("\n");
}

export default function (pi: ExtensionAPI) {
  const tool = (event: any) => ({
    tool_name: TOOLS[event.toolName] ?? event.toolName, tool_use_id: event.toolCallId,
  });
  pi.on("session_start", (event: any, ctx) => send("SessionStart", ctx.sessionManager.getSessionId(), {
    source: event.reason ?? "", cwd: ctx.cwd, model: ctx.model?.id ?? "",
    transcript_path: ctx.sessionManager.getSessionFile() ?? "",
  }));
  // Start and end, not tool_call: the gate's refusal ends a call before later extensions see it.
  pi.on("tool_execution_start", (event: any, ctx) =>
    send("PreToolUse", ctx.sessionManager.getSessionId(), { ...tool(event), tool_input: event.args }));
  pi.on("tool_execution_end", (event: any, ctx) => {
    const text = textOf(event.result);
    send(event.isError ? "PostToolUseFailure" : "PostToolUse", ctx.sessionManager.getSessionId(),
      { ...tool(event), ...(event.isError ? { error: text } : { tool_response: { stdout: text } }) });
  });
  pi.on("session_shutdown", (event: any, ctx) =>
    send("SessionEnd", ctx.sessionManager.getSessionId(), { reason: event.reason ?? "" }));
}
