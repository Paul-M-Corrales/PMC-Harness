"""Structural Codex adapter checks; no client, installation or global path is used."""
import io
import json
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tests"))

import codex_agents as adapter  # noqa: E402
import codex_skills as skill_adapter  # noqa: E402
import install_codex as codex_installer  # noqa: E402
import install_skills as installer  # noqa: E402
import validate_skills as validator  # noqa: E402
from test_agents import make_agents  # noqa: E402


class CodexAgentFormatTest(unittest.TestCase):
    def test_all_native_agents_parse_and_reuse_canonical_role_bodies(self):
        self.assertEqual(len(adapter.CODEX_FILES), 7)
        for claude_name, codex_name in zip(adapter.CLAUDE_FILES, adapter.CODEX_FILES):
            with self.subTest(agent=codex_name):
                source = REPO / "agents" / claude_name
                native = REPO / "codex" / "agents" / codex_name
                self.assertEqual(native.read_bytes(), adapter.render(source))
                self.assertEqual(adapter.validate(native), [])
                front, body = validator.split_frontmatter(source.read_text(encoding="utf-8"))
                claude = validator.yaml.safe_load(front)
                codex = tomllib.loads(native.read_text(encoding="utf-8"))
                self.assertEqual(codex["name"], claude["name"])
                self.assertEqual(codex["description"], claude["description"])
                self.assertTrue(codex["developer_instructions"].endswith(body.strip() + "\n"))

    def test_security_role_reduces_supported_codex_capabilities(self):
        native = REPO / "codex" / "agents" / "pmc-security.toml"
        data = tomllib.loads(native.read_text(encoding="utf-8"))
        self.assertEqual(data["features"], dict.fromkeys(adapter.SECURITY_FEATURES, False))
        for name in adapter.CODEX_FILES:
            if name != "pmc-security.toml":
                self.assertNotIn("features", tomllib.loads((native.parent / name).read_text(encoding="utf-8")))

    def test_invalid_toml_and_changed_identity_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "pmc-qa.toml"
            path.write_text('name = "pmc-backend"\ndescription = "x"\ndeveloper_instructions = "x"\n',
                            encoding="utf-8")
            self.assertTrue(any("name" in error for error in adapter.validate(path)))
            path.write_text('name = "pmc-qa"\ndescription = "x"\ndeveloper_instructions = "x"\n'
                            'approval_policy = "never"\n', encoding="utf-8")
            self.assertTrue(any("unexpected" in error for error in adapter.validate(path)))
            path.write_text('name = "pmc-qa"\nname = "pmc-qa"\n', encoding="utf-8")
            self.assertTrue(adapter.validate(path))

    def test_generator_cannot_write_to_an_installation(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp)
            output = io.StringIO()
            with redirect_stdout(output):
                code = adapter.main(["--output", str(dest), "--write"])
            self.assertEqual(code, 2)
            self.assertEqual(list(dest.iterdir()), [])


class ClaudeInstallerIsolationTest(unittest.TestCase):
    def test_existing_claude_agent_inventory_and_manifest_are_unchanged(self):
        self.assertEqual(installer.AGENT_FILES, validator.AGENT_FILES)
        self.assertEqual(installer.KINDS, ("skills", "agents"))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = make_agents(root / "claude source")
            target = root / "claude target"
            target.mkdir()
            output = io.StringIO()
            with redirect_stdout(output):
                code = installer.main(["--agents-source-root", str(source), "--agents-target", str(target),
                                       "--format", "json", "--apply"])
            self.assertEqual(code, 0, output.getvalue())
            report = json.loads(output.getvalue())
            self.assertEqual(report["agents"]["result"], "ok")
            manifest = json.loads((target / installer.META_DIR / installer.MANIFEST_NAME).read_text(encoding="utf-8"))
            self.assertEqual(manifest["kind"], "agents")
            self.assertEqual(set(manifest["files"]), set(validator.AGENT_FILES))
            self.assertFalse(list(target.glob("*.toml")))


class CodexSkillStageTest(unittest.TestCase):
    def test_stage_has_codex_frontmatter_and_unchanged_resources(self):
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp) / "stage"
            skill_adapter.prepare(REPO / "skills", stage)
            self.assertEqual({p.name for p in stage.iterdir()}, set(codex_installer.SKILLS))
            for name in installer.SKILLS:
                with self.subTest(skill=name):
                    source = REPO / "skills" / name
                    target = stage / name
                    self.assertFalse(validator.validate_skill(target).errors)
                    front, body = validator.split_frontmatter((target / "SKILL.md").read_text(encoding="utf-8"))
                    fields = validator.yaml.safe_load(front)
                    self.assertFalse(set(fields) - skill_adapter.CODEX_FIELDS)
                    source_body = validator.split_frontmatter((source / "SKILL.md").read_text(encoding="utf-8"))[1]
                    self.assertEqual(body, source_body + (skill_adapter.PMC_NOTE if name == "pmc" else ""))
                    for resource in source.rglob("*"):
                        if resource.is_file() and resource.name != "SKILL.md":
                            self.assertEqual((target / resource.relative_to(source)).read_bytes(), resource.read_bytes())
                    policy = target / "agents" / "openai.yaml"
                    self.assertEqual(policy.exists(), name in ("pmc", "handoff"))
                    if policy.exists():
                        self.assertEqual(policy.read_bytes(), skill_adapter.EXPLICIT_POLICY)
            for name in codex_installer.ROLES:
                with self.subTest(role=name):
                    skill = stage / name / "SKILL.md"
                    self.assertFalse(validator.validate_skill(stage / name).errors)
                    body = validator.split_frontmatter(skill.read_text(encoding="utf-8"))[1]
                    canonical = (REPO / "agents" / (name + ".md")).read_text(encoding="utf-8")
                    self.assertIn(validator.split_frontmatter(canonical)[1].strip(), body)
                    self.assertIn("not a spawned subagent", body)

    def test_existing_installer_accepts_staged_skills_without_changing_claude_agent_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            stage = root / "stage"
            target = root / "codex skills"
            target.mkdir()
            skill_adapter.prepare(REPO / "skills", stage)
            output = io.StringIO()
            with redirect_stdout(output):
                code = installer.main(["--source-root", str(stage), "--target", str(target),
                                       "--format", "json"])
            self.assertEqual(code, 0, output.getvalue())
            self.assertEqual(list(target.iterdir()), [])
            output = io.StringIO()
            with redirect_stdout(output):
                code = installer.main(["--source-root", str(stage), "--target", str(target),
                                       "--format", "json", "--apply"])
            self.assertEqual(code, 0, output.getvalue())
            manifest = json.loads((target / installer.META_DIR / installer.MANIFEST_NAME).read_text(encoding="utf-8"))
            self.assertNotIn("kind", manifest)
            self.assertEqual({key.split("/")[0] for key in manifest["files"]}, set(installer.SKILLS))
            self.assertFalse(list(target.rglob("*.toml")))

    def test_stage_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp) / "stage"
            stage.mkdir()
            sentinel = stage / "keep.txt"
            sentinel.write_text("mine", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "already exists"):
                skill_adapter.prepare(REPO / "skills", stage)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "mine")


if __name__ == "__main__":
    unittest.main()
