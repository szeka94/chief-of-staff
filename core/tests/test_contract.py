"""Snapshot what an unchanged fork's sessions see, without launching them."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from test_cos_mcp import ROOT, Base, cos_mcp, hub

GOLDEN = Path(__file__).with_name("golden")
# Name each changed tool here, with the phase that changed it.
CHANGED: list[str] = [
    "restart",  # managed reload status and an explicit subsequent reload
    "status", "open_agent",  # H2, H3, S6 and S7 (specialists), B7 (bus), H6 and H7 (in both), H8 (in log)
    "close_agent",  # H3, S7 (specialist store)
    "list_agents", "send", "raise",  # H4, L2, H6 and H7 (send in both), H8 (send in log)
    "read_messages", "resolve",  # B7 (bus), H6 and H7 (read_messages in both), H8 (read_messages in log)
    "check",  # H8 (absent in log)
    "stop", "ready_to_stop",  # L1 (opt-in)
    "herdr_space", "herdr_open", "herdr_arrange", "herdr_close", "herdr_shot",  # own-space Herdr tools (managers)
    "journal",  # new: the manager's and initiative managers' journal line
    "feedback_guide", "feedback", "feedback_history", "feedback_triage",
    "progress",  # private work history
    "decide_permission",  # advertised before assigning Pi permission requests
    "notify_when",  # new: callbacks instead of polling
    "set_codex_model",
    "push_worker",  # new: an initiative manager pushes what a worker's push was refused for
    "review_guide",  # new: how a worker reviews its own change
    "usage",  # new: who spent what, per initiative and agent role
]


class Contract(Base):
    """The MCP replies and defaults come from the same code used by sessions."""

    def setUp(self) -> None:
        """Give launch and hub probes an isolated environment as well as a fake Herdr."""
        super().setUp()
        self.write_golden = os.environ.get("COS_GOLDEN_WRITE") == "1"
        env = {"HOME": str(self.home), "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"]}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def snapshot_bytes(self, data: object) -> bytes:
        """Keep order and text intact apart from the two location placeholders."""
        text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
        return text.replace(str(self.home), "<HOME>").replace(str(ROOT), "<ROOT>").encode("utf-8")

    def assert_golden(self, name: str, data: object) -> None:
        """Compare bytes by default; only deliberate runs replace the working baselines."""
        path = GOLDEN / name
        actual = self.snapshot_bytes(data)
        if self.write_golden:
            path.write_bytes(actual)
        expected = path.read_bytes()
        if actual != expected:
            self.assertMultiLineEqual(expected.decode("utf-8"), actual.decode("utf-8"), name)

    def reviewer(self) -> cos_mcp.Hub:
        """Put a waiting pi request in a spool of its own for a Claude initiative manager."""
        spool = hub.Spool(self.spool.root / "review")
        cos_mcp.policy.save_record(
            spool.root,
            "requests",
            {
                "id": "r-" + "0" * 32,
                "state": "pending",
                "reviewer": "t2",
                "reviewer_role": hub.INITIATIVE_MANAGER,
                "identity": [str(self.home.resolve()), "shop", hub.AGENT],
            },
        )
        with mock.patch.object(self, "spool", spool):
            return self.hub(self.shop, "t2")

    def sessions(self) -> dict[str, cos_mcp.Hub]:
        """Construct the nine session shapes using the real hub gates."""
        ticket = self.shell("t3")
        # A ticket has no hub of its own; ask what the catalog exposes to its discovered role.
        ticket.role = ticket.whoami(ticket.directory()).role
        self.assertEqual(ticket.role, hub.TICKET_AGENT)
        with mock.patch.dict(os.environ, {"COS_HARNESS": "pi"}):
            pi_agent = self.hub(self.shop, "t3", agent=True, opened_by="t2")
            pi_initiative_manager = self.hub(self.shop, "t2")
        spool = hub.Spool(self.spool.root / "with-sessions")
        (spool.root / "sessions").mkdir(parents=True)
        with mock.patch.object(self, "spool", spool):
            with_sessions = self.hub(self.shop, "t2")
        return {
            "manager_channel": self.hub(self.home, "t1"),
            "manager_without_channel": self.hub(self.home, "t1", channel=False),
            "initiative_manager": self.hub(self.shop, "t2"),
            "agent": self.hub(self.shop, "t3", agent=True, opened_by="t2"),
            "ticket_agent": ticket,
            "pi_agent": pi_agent,
            "pi_initiative_manager": pi_initiative_manager,
            "initiative_manager_with_sessions": with_sessions,
            "pi_permission_reviewer": self.reviewer(),
        }

    def catalog(self, session: cos_mcp.Hub) -> list[dict]:
        """Omit only the Python handler, which never crosses the wire."""
        return [{key: value for key, value in tool.items() if key != "handler"} for tool in session.tools()]

    def mcp_replies(self, session: cos_mcp.Hub) -> dict[str, dict | None]:
        """Record replies to fixed MCP requests without starting a server loop."""
        server = cos_mcp.Server(session, out=io.StringIO())
        return {
            "initialize": server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
            "tools/list": server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        }

    def claude_argv(self) -> dict[str, list[str]]:
        """Capture manager, initiative-manager and worker arguments without executing them."""
        cli = cos_mcp.cos_cli
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(hub.main(["args", str(self.home)]), 0)
        ini = cos_mcp.ini_lib.load(self.home, "shop")
        cos = cli.Cos(self.home, herdr=self.herdr)
        agent = hub.claude_args(self.shop, opened_by="t2", initiative="shop")
        choice = cli.harness.resolve(cos_mcp.instance.load(self.home), ini, hub.AGENT)
        return {
            "hub_args": out.getvalue().splitlines(),
            "initiative_manager_argv": cos.argv(ini, ini.parts["manager"]),
            "agent_hub_args": agent,
            "agent_argv": cli.harness.wrap(["claude", *agent], choice, "shop"),
        }

    def template_check(self) -> dict[str, str | int]:
        """Render the stock initiative without opening a tab, then run the check command."""
        cli = cos_mcp.cos_cli
        note = self.shop / "initiative.toml"
        template = ROOT / "core" / "templates" / note.name
        note.write_text(cli.fill(template, {"name": "shop", "folder_line": ""}), encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.multiple(cli, HOME=self.home, Herdr=lambda: self.herdr):
            status = cli.main(["check", "shop"])
        return {"exit_code": status, "stdout": out.getvalue()}

    def defaults(self) -> dict[str, object]:
        """Read default sources without polling, the fork pattern, and the policy digest."""
        sources = cos_mcp.watch.load_sources(ROOT / "core" / "sources", home=self.home)
        launcher = (ROOT / "bin" / "manager").read_text(encoding="utf-8")
        match = re.search(r"^FORK_LOCAL='(.*)'$", launcher, re.MULTILINE)
        assert match is not None, "No FORK_LOCAL assignment in bin/manager"
        fork_local = match[1].replace(r"|store|owner|\.signals", r"|\.signals", 1)
        return {
            "default_sources": [{"name": source.name, "every": source.every} for source in sources],
            "FORK_LOCAL": fork_local,
            "policy_defaults_sha256": hashlib.sha256(cos_mcp.policy.DEFAULTS.read_bytes()).hexdigest(),
        }

    def test_contract(self) -> None:
        """Compare the current catalog, wire replies, launcher arguments and defaults."""
        sessions = self.sessions()
        self.assert_golden("hub-tools.json", {name: self.catalog(session) for name, session in sessions.items()})
        self.assert_golden(
            "contract.json",
            {
                "mcp": {name: self.mcp_replies(session) for name, session in sessions.items()},
                "claude": self.claude_argv(),
                "cos_check": self.template_check(),
                **self.defaults(),
            },
        )

    def test_opted_in_raise(self) -> None:
        """Snapshot only the changed tool in a home that enabled Bash grants."""
        path = self.home / "manager.toml"
        with path.open("a", encoding="utf-8") as config:
            config.write("\n[attention]\naction_grants = true\nrelay = [\"Bash(echo *)\"]\n")
        tools = self.catalog(self.hub(self.home, "t1"))
        self.assert_golden("exact-action-grants.json", next(tool for tool in tools if tool["name"] == "raise"))

    def test_original_tools(self) -> None:
        """Check the frozen original even when the working snapshots are being regenerated."""
        original: dict[str, list[dict]] = json.loads((GOLDEN / "hub-tools.dev.json").read_bytes())
        sessions = self.sessions()
        for name, tools in original.items():
            with self.subTest(session=name):
                expected = [tool for tool in tools if tool["name"] not in CHANGED]
                actual = [tool for tool in self.catalog(sessions[name]) if tool["name"] not in CHANGED]
                self.assertEqual(self.snapshot_bytes(expected), self.snapshot_bytes(actual))

    def test_opted_in_specialists(self) -> None:
        """Snapshot the changed tools in a home with a specialist store."""
        (self.home / "store" / "specialists").mkdir(parents=True)
        tools = self.catalog(self.hub(self.home, "t1"))
        changed = {"status", "open_agent", "close_agent"}
        self.assert_golden("specialist-jobs.json", [tool for tool in tools if tool["name"] in changed])

    def test_opted_in_bus(self) -> None:
        """Snapshot the bus-only catalog and instructions for eligible and ineligible sessions."""
        (self.home / "manager.toml").write_text('[signals]\nengine = "bus"\n', encoding="utf-8")
        sessions = {
            "manager_channel": self.hub(self.home, "t1"),
            "manager_without_channel": self.hub(self.home, "t1", channel=False),
            "initiative_manager": self.hub(self.shop, "t2"),
            "agent": self.hub(self.shop, "t3", agent=True, opened_by="t2"),
        }
        shape = {}
        for name, session in sessions.items():
            catalog = self.catalog(session)
            shape[name] = {
                "instructions": cos_mcp.Server(session, out=io.StringIO()).instructions(),
                "order": [tool["name"] for tool in catalog],
                "tools": [tool for tool in catalog if tool["name"] in {"read_messages", "resolve", "status"}],
            }
        self.assert_golden("signals-bus.json", shape)

    def test_opted_in_log(self) -> None:
        """Snapshot the opted-in tool and instructions changes without altering the default."""
        (self.home / "manager.toml").write_text('[hub]\nmessages = "log"\n', encoding="utf-8")
        sessions = {
            "manager": self.hub(self.home, "t1"),
            "initiative_manager": self.hub(self.shop, "t2"),
            "worker": self.hub(self.shop, "t3", agent=True, opened_by="t2"),
        }
        shape = {}
        for name, session in sessions.items():
            catalog = self.catalog(session)
            order = [tool["name"] for tool in catalog]
            self.assertNotIn("check", order)
            shape[name] = {
                "instructions": cos_mcp.Server(session, out=io.StringIO()).instructions(),
                "order": order,
                "tools": [tool for tool in catalog if tool["name"] in {"send", "read_messages", "status"}],
            }
        self.assert_golden("mailbox-retirement.json", shape)

    def test_opted_in_chat(self) -> None:
        """Snapshot where `show` sits in each session's list, and the tool itself, with chat on."""
        with (self.home / "manager.toml").open("a", encoding="utf-8") as config:
            config.write("\n[chat]\nenabled = true\n")
        sessions = self.sessions()
        catalogs = {name: self.catalog(session) for name, session in sessions.items()}
        show = [tool for tool in catalogs["manager_channel"] if tool["name"] == "show"]
        self.assertTrue(all(show == [t for t in tools if t["name"] == "show"] for tools in catalogs.values()))
        self.assert_golden("chat.json", {
            "order": {name: [tool["name"] for tool in tools] for name, tools in catalogs.items()},
            "show": show,
        })

    def test_opted_in_wind_down(self) -> None:
        """Snapshot only the wind-down tools in opted-in sessions."""
        (self.home / "manager.toml").write_text('[cos]\nstop = "wind-down"\n', encoding="utf-8")
        sessions = {
            "manager": self.hub(self.home, "t1"),
            "initiative_manager": self.hub(self.shop, "t2"),
            "worker": self.hub(self.shop, "t3", agent=True, opened_by="t2"),
        }
        self.assert_golden("wind-down.json", {
            name: [tool for tool in self.catalog(session) if tool["name"] in {"stop", "ready_to_stop"}]
            for name, session in sessions.items()
        })
