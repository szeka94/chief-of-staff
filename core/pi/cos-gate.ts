import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const POLICY = fileURLToPath(new URL("../bin/policy.py", import.meta.url));

export default function (pi: ExtensionAPI) {
  const leftOut = new Map<string, string[]>();  // call id: the hidden paths its search skips

  pi.on("tool_call", (event, ctx) => {
    const { COS_INITIATIVE, COS_ROLE } = process.env;
    const head = `Blocked by policy (${COS_INITIATIVE || "?"}, ${COS_ROLE || "?"})`;
    let blocked = `${head}: \`${event.toolName}\`.`;
    try {
      const call = JSON.stringify({ tool: event.toolName, input: event.input });
      blocked = `${head}: \`${call}\`.`;
      const check = spawnSync("python3", [POLICY, "check", "--json"], {
        cwd: ctx.cwd, input: call, encoding: "utf8", timeout: 5000, killSignal: "SIGKILL",
      });
      if (!check.error && check.status === 0) {
        const { decision, rule, reason, denial, call: shown, command, left_out: hidden } = JSON.parse(check.stdout);
        if (typeof shown === "string" && shown) blocked = `${head}: \`${shown}\`.`;
        if (typeof rule === "string" && typeof reason === "string") {
          if (decision === "allow" && denial === "" && command === undefined) return;
          // The same search, told to leave the hidden paths out.
          if (decision === "allow" && denial === "" && event.toolName === "bash" &&
              typeof command === "string" && command && Array.isArray(hidden) && hidden.length) {
            (event.input as { command: string }).command = command;
            leftOut.set(event.toolCallId, hidden.map(String));
            return;
          }
          if (decision === "deny" && typeof denial === "string" && /^d-[0-9a-f]{32}$/.test(denial)) {
            return { block: true, reason: `${blocked} Denial ${denial}. If the work needs it, call ` +
              "`request_permission` with this denial and why, then carry on with what you can do: the answer " +
              "arrives as a message. Don't retry it and don't work around it." };
          }
        }
      }
    } catch {
      // A failed check is not permission, and may not have left a denial to ask about.
    }
    return { block: true, reason: `${blocked} The policy check failed. No denial id is available. ` +
      "Tell your reviewer and carry on with what you can do. Don't retry it and don't work around it." };
  });

  // Say so, or "no match" would read as "it isn't there".
  pi.on("tool_result", (event) => {
    const hidden = leftOut.get(event.toolCallId);
    if (!hidden) return;
    leftOut.delete(event.toolCallId);
    const text = `[Left out of this search by policy, with what else has the same name: ${hidden.join(", ")}]`;
    return { content: [...event.content, { type: "text", text }] };
  });
}
