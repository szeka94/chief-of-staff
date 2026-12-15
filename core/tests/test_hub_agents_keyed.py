"""Check the resumed hub configuration against the caller's injected place."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import agent_record
from test_cos_mcp import Base, hub


class KeyedResumeTests(Base):
    def test_resume_uses_the_running_hubs_place(self):
        session = "12345678-1234-1234-1234-123456789abc"
        self.herdr.labels["t3"] = {
            "cos": "1",
            "cos.role": hub.AGENT,
            "cos.session": session,
            "cos.opened_by": "t2",
        }
        self.herdr.cwd["t3"] = str(self.folder)
        self.herdr.spaces[1]["tabs"][1]["argv"] = ["claude"]
        account = Path(self.tmp.name) / "account"
        key = re.sub(r"[^a-zA-Z0-9-]", "-", str(self.folder))
        path = account / ".claude/projects" / key / f"{session}.jsonl"
        path.parent.mkdir(parents=True)
        path.touch()
        caller = self.hub(self.shop, "t2")
        caller.close_agent("t3")
        caller.place = caller.place._replace(key="demo-shop", hub_dir=self.home / "shop-hub")
        record = agent_record.load(self.home, session)
        argv, _ = caller._resume_command(caller.load("shop"), record, user_home=account, harness=None)
        self.assertEqual(argv[-2:], hub.claude_args(self.home, opened_by="t2", at=caller.place))
