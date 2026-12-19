"""Codex adapter installation in disposable project and personal roots."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import install_codex as adapter  # noqa: E402


class CodexInstallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name) / "pilot"
        self.project.mkdir()
        self.files = adapter.owned_files(REPO)

    def test_preview_apply_manifest_and_recovery(self):
        before = list(self.project.iterdir())
        check = adapter.plan(self.project, self.files)
        self.assertFalse(check["blocked"])
        self.assertEqual(set(r["state"] for r in check["rows"]), {"new"})
        self.assertEqual(list(self.project.iterdir()), before)
        ident = adapter.apply(self.project, self.files, check)
        manifest = json.loads((self.project / adapter.META / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["engine"], "codex")
        self.assertEqual(set(manifest["files"]), set(self.files))
        self.assertEqual(len(list((self.project / ".codex" / "agents").glob("pmc-*.toml"))), 7)
        self.assertEqual(len(list((self.project / ".agents" / "skills").glob("*/SKILL.md"))), 13)
        self.assertEqual(set(r["state"] for r in adapter.plan(self.project, self.files)["rows"]), {"identical"})
        adapter.recover(self.project, ident)
        self.assertFalse((self.project / adapter.META / "manifest.json").exists())
        self.assertEqual(set(r["state"] for r in adapter.plan(self.project, self.files)["rows"]), {"new"})

    def test_foreign_change_blocks_all_files(self):
        target = adapter.destination(self.project, "agents/pmc-security.toml")
        target.parent.mkdir(parents=True)
        target.write_text("my agent", encoding="utf-8")
        check = adapter.plan(self.project, self.files)
        self.assertTrue(check["blocked"])
        with self.assertRaises(ValueError):
            adapter.apply(self.project, self.files, check)
        self.assertEqual(target.read_text(encoding="utf-8"), "my agent")
        self.assertFalse((self.project / adapter.META).exists())

    def test_recovery_refuses_user_edit(self):
        ident = adapter.apply(self.project, self.files, adapter.plan(self.project, self.files))
        target = adapter.destination(self.project, "agents/pmc-security.toml")
        target.write_text("my edit", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed after install"):
            adapter.recover(self.project, ident)
        self.assertEqual(target.read_text(encoding="utf-8"), "my edit")

    def test_personal_install_update_and_recovery_preserve_other_files(self):
        home = self.project
        unrelated = home / ".codex" / "config.toml"
        unrelated.parent.mkdir()
        unrelated.write_text("model = 'personal'\n", encoding="utf-8")
        foreign = home / ".agents" / "skills" / "other" / "SKILL.md"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("other skill", encoding="utf-8")
        check = adapter.plan(home, self.files, personal=True)
        self.assertEqual({row["state"] for row in check["rows"]}, {"new"})
        first = adapter.apply(home, self.files, check, personal=True)
        manifest = home / ".codex" / adapter.META / "manifest.json"
        self.assertEqual(len(json.loads(manifest.read_text())["files"]), 45)
        self.assertEqual(len(list((home / ".agents" / "skills").glob("*/SKILL.md"))), 14)
        newer = dict(self.files)
        key = "skills/pmc-security/SKILL.md"
        newer[key] += b"\nPersonal update fixture.\n"
        update = adapter.plan(home, newer, personal=True)
        self.assertEqual(sum(row["state"] == "update" for row in update["rows"]), 1)
        second = adapter.apply(home, newer, update, personal=True)
        adapter.recover(home, second, personal=True)
        self.assertEqual(adapter.plan(home, self.files, personal=True)["rows"][0]["state"], "identical")
        adapter.recover(home, first, personal=True)
        self.assertFalse(manifest.exists())
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "model = 'personal'\n")
        self.assertEqual(foreign.read_text(encoding="utf-8"), "other skill")

    def test_personal_conflict_blocks_without_touching_foreign_file(self):
        home = self.project
        foreign = home / ".agents" / "skills" / "pmc-security" / "SKILL.md"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("my personal skill", encoding="utf-8")
        check = adapter.plan(home, self.files, personal=True)
        self.assertTrue(check["blocked"])
        with self.assertRaises(ValueError):
            adapter.apply(home, self.files, check, personal=True)
        self.assertEqual(foreign.read_text(encoding="utf-8"), "my personal skill")
        self.assertFalse((home / ".codex" / adapter.META).exists())


if __name__ == "__main__":
    unittest.main()
