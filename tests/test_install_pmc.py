"""Unified personal installer tests; all homes are disposable."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import install_codex  # noqa: E402
import install_pmc  # noqa: E402
import install_skills  # noqa: E402


class PersonalInstallerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()

    def recover_claude(self, target: Path, ident: str, kind: str) -> None:
        args = (["--target", str(target)] if kind == "skills" else
                ["--agents-target", str(target), "--kind", "agents"])
        args += ["--recover", ident, "--apply", "--format", "json"]
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = install_skills.main(args)
        self.assertEqual(code, 0, output.getvalue())

    def test_preview_install_and_recover_both(self):
        config = self.home / ".codex" / "config.toml"
        config.parent.mkdir()
        config.write_text("personal = true\n", encoding="utf-8")
        before = sorted(str(path.relative_to(self.home)) for path in self.home.rglob("*"))
        preview = install_pmc.run(self.home, "both")
        self.assertEqual(preview["result"], "ready")
        self.assertEqual(preview["codex"]["summary"]["new"], 45)
        self.assertEqual(before, sorted(str(path.relative_to(self.home)) for path in self.home.rglob("*")))
        result = install_pmc.run(self.home, "both", apply=True)
        self.assertEqual(result["result"], "installed")
        self.assertEqual(install_pmc.run(self.home, "both")["codex"]["summary"]["identical"], 45)
        self.assertEqual(len(list((self.home / ".claude" / "skills").glob("*/SKILL.md"))), 6)
        self.assertEqual(len(list((self.home / ".claude" / "agents").glob("pmc-*.md"))), 7)
        self.assertEqual(len(list((self.home / ".agents" / "skills").glob("*/SKILL.md"))), 13)
        self.assertEqual(len(list((self.home / ".codex" / "agents").glob("pmc-*.toml"))), 7)
        install_codex.recover(self.home, result["codex"]["backup_id"], personal=True)
        claude = result["claude"]["applied"]
        self.recover_claude(self.home / ".claude" / "agents",
                            claude["agents"]["applied"]["backup_id"], "agents")
        self.recover_claude(self.home / ".claude" / "skills",
                            claude["applied"]["backup_id"], "skills")
        self.assertEqual(config.read_text(encoding="utf-8"), "personal = true\n")
        self.assertFalse((self.home / ".codex" / install_codex.META / "manifest.json").exists())

    def test_codex_conflict_blocks_both_before_claude_install(self):
        foreign = self.home / ".agents" / "skills" / "pmc" / "SKILL.md"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("foreign", encoding="utf-8")
        result = install_pmc.run(self.home, "both", apply=True)
        self.assertEqual(result["result"], "blocked")
        self.assertEqual(foreign.read_text(encoding="utf-8"), "foreign")
        self.assertFalse((self.home / ".claude").exists())
        self.assertFalse((self.home / ".codex" / install_codex.META).exists())

    def test_claude_conflict_blocks_codex_before_any_install(self):
        foreign = self.home / ".claude" / "skills" / "pmc" / "SKILL.md"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("foreign", encoding="utf-8")
        result = install_pmc.run(self.home, "both", apply=True)
        self.assertEqual(result["result"], "blocked")
        self.assertEqual(foreign.read_text(encoding="utf-8"), "foreign")
        self.assertFalse((self.home / ".agents").exists())
        self.assertFalse((self.home / ".codex").exists())


if __name__ == "__main__":
    unittest.main()
