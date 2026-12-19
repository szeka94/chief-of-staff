"""Exercise manager instruction delivery and the on-disk transition."""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from skillstore import context
from skillstore.assembly import Session, assemble
from test_cos_mcp import ROOT, Base, cos_mcp


class ManagerContext(Base):
    """Use a real scoped manager home with fake hub transport."""

    def test_scoped_delivery_preview_and_assembly(self) -> None:
        """A manager gets its own project and rendered skills. Workers get neither."""
        for name in ("mission", "charter", "playbook", "state"):
            (self.shop / f"{name}.md").write_text(f"private-{name}")
        for operation, name in (("add", "ship"), ("extend", "records"), ("replace", "signals")):
            folder = self.shop / "skills" / operation / name
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"private-{operation}")
        server = cos_mcp.Server(self.hub(self.shop, "t2"), out=io.StringIO())
        prompt = server.instructions()
        for key in ("mission", "charter", "playbook", "state", "add", "extend", "replace"):
            self.assertIn(f"private-{key}", prompt)
        worker = cos_mcp.Server(self.hub(self.shop, "t3", agent=True), out=io.StringIO())
        self.assertNotIn("private-", worker.instructions())
        self.assertNotIn("private-", context.compose(self.home))
        command = [sys.executable, str(ROOT / "core/bin/cos.py")]
        preview = subprocess.check_output([*command, "context", "shop", "--home", str(self.home)], text=True)
        self.assertIn(preview.strip(), prompt)
        effective = subprocess.check_output(
            [*command, "skills", "shop", "--effective", "--home", str(self.home)], text=True
        )
        session = Session(self.home, "initiative-manager", "shop")
        folder = assemble(session, ROOT, "shop--im", self.home).folder / ".claude/skills"
        records = (folder / "records/SKILL.md").read_text()
        self.assertIn("name: records", records)
        self.assertIn("private-extend", records)
        self.assertIn(records, effective)
        self.assertEqual((folder / "signals/SKILL.md").read_text(), "private-replace")
        self.assertEqual((folder / "ship/SKILL.md").read_text(), "private-add")

    def test_conflicting_operations_fail_before_publication(self) -> None:
        """A conflicting rule leaves the last successful assembly usable."""
        session = Session(self.home, "initiative-manager", "shop")
        target = assemble(session, ROOT, "shop--im", self.home).folder
        original = (target / "manifest.json").read_bytes()
        for operation in ("extend", "replace"):
            folder = self.shop / "skills" / operation / "records"
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text("local procedure")
        with self.assertRaisesRegex(ValueError, "conflicting local skill"):
            assemble(session, ROOT, "shop--im", self.home)
        self.assertEqual((target / "manifest.json").read_bytes(), original)

    def test_move_preflights_conflicts_and_retries(self) -> None:
        """A conflict anywhere keeps the old rules, then a successful retry cleans up."""
        for scope, name in ((self.home, "records"), (self.shop, "initiative-manager")):
            old = scope / "overrides"
            old.mkdir()
            (old / f"{name}.md").write_text(name)
        playbook = self.shop / "playbook.md"
        playbook.write_text("existing")
        command = [sys.executable, str(ROOT / "core/bin/migrate-playbooks.py")]
        result = subprocess.run(command, cwd=self.home, capture_output=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(playbook.read_text(), "existing")
        self.assertTrue((self.home / "overrides/records.md").exists())
        playbook.unlink()
        for _ in range(2):
            subprocess.run(command, cwd=self.home, check=True)
        self.assertEqual(playbook.read_text(), "initiative-manager")
        self.assertEqual((self.home / "skills/extend/records/SKILL.md").read_text(), "records")
        self.assertFalse(list(Path(self.home).rglob("overrides")))
