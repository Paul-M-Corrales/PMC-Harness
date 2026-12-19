import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import validate_skills as vs  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


def make_skill(root: Path, dirname: str, frontmatter: str, body: str = "Do the thing.\n", extra=None) -> Path:
    skill = root / dirname
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\n{frontmatter}\n---\n{body}", encoding="utf-8")
    for rel, content in (extra or {}).items():
        target = skill / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return skill


class ValidatorTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def errors(self, skill: Path) -> str:
        return "\n".join(vs.validate_skill(skill).errors)

    def assertInvalid(self, skill: Path, fragment: str):
        text = self.errors(skill)
        self.assertTrue(text, "expected validation errors")
        self.assertIn(fragment, text)

    # ---- valid
    def test_minimal_valid(self):
        skill = make_skill(self.root, "my-skill", "name: my-skill\ndescription: Does X. Use when Y.")
        result = vs.validate_skill(skill)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.warnings, [])

    def test_all_optional_fields_valid(self):
        fm = (
            "name: my-skill\ndescription: Does X.\nlicense: MIT\ncompatibility: Needs git\n"
            'metadata:\n  author: me\n  version: "1.0"\nallowed-tools: Bash(git:*) Read'
        )
        self.assertEqual(vs.validate_skill(make_skill(self.root, "my-skill", fm)).errors, [])

    def test_crlf_file_is_accepted(self):
        skill = self.root / "crlf-skill"
        skill.mkdir()
        (skill / "SKILL.md").write_bytes(b"---\r\nname: crlf-skill\r\ndescription: Does X.\r\n---\r\nBody.\r\n")
        self.assertEqual(vs.validate_skill(skill).errors, [])

    # ---- names
    def test_name_with_uppercase(self):
        self.assertInvalid(make_skill(self.root, "My-Skill", "name: My-Skill\ndescription: d"), "lowercase")

    def test_name_leading_trailing_and_double_hyphen(self):
        for bad in ("-skill", "skill-", "my--skill"):
            with self.subTest(name=bad):
                root = self.root / bad.replace("-", "_") / "x"
                root.mkdir(parents=True, exist_ok=True)
                skill = make_skill(root, bad, f"name: {bad}\ndescription: d")
                self.assertInvalid(skill, "hyphen")

    def test_name_too_long(self):
        name = "a" * 65
        self.assertInvalid(make_skill(self.root, name, f"name: {name}\ndescription: d"), "maximum is 64")

    def test_name_64_chars_ok(self):
        name = "a" * 64
        self.assertEqual(self.errors(make_skill(self.root, name, f"name: {name}\ndescription: d")), "")

    def test_name_mismatch_with_directory(self):
        self.assertInvalid(make_skill(self.root, "folder", "name: other\ndescription: d"), "must match the skill directory")

    def test_name_missing(self):
        self.assertInvalid(make_skill(self.root, "s", "description: d"), "missing required field 'name'")

    # ---- types / YAML booleans
    def test_name_yaml_boolean_rejected(self):
        for value in ("no", "yes", "true", "off"):
            with self.subTest(value=value):
                root = self.root / f"b-{value}"
                root.mkdir()
                self.assertInvalid(make_skill(root, value, f"name: {value}\ndescription: d"), "must be a string, got bool")

    def test_name_number_rejected(self):
        self.assertInvalid(make_skill(self.root, "123", "name: 123\ndescription: d"), "got int")

    def test_description_boolean_and_number_rejected(self):
        self.assertInvalid(make_skill(self.root, "s", "name: s\ndescription: true"), "'description' must be a string")
        root = self.root / "n"
        root.mkdir()
        self.assertInvalid(make_skill(root, "s", "name: s\ndescription: 5"), "'description' must be a string")

    def test_description_empty_and_too_long(self):
        self.assertInvalid(make_skill(self.root, "s", 'name: s\ndescription: ""'), "must not be empty")
        root = self.root / "long"
        root.mkdir()
        self.assertInvalid(make_skill(root, "s", f"name: s\ndescription: {'x' * 1025}"), "maximum is 1024")

    def test_description_1024_ok(self):
        self.assertEqual(self.errors(make_skill(self.root, "s", f"name: s\ndescription: {'x' * 1024}")), "")

    def test_description_missing(self):
        self.assertInvalid(make_skill(self.root, "s", "name: s"), "missing required field 'description'")

    def test_optional_fields_wrong_types(self):
        cases = {
            "license: true": "'license'",
            "compatibility: 3": "'compatibility'",
            "allowed-tools:\n  - Read": "'allowed-tools'",
            "license: ''": "'license'",
        }
        for extra, fragment in cases.items():
            with self.subTest(extra=extra):
                root = self.root / f"t{abs(hash(extra))}"
                root.mkdir()
                self.assertInvalid(make_skill(root, "s", f"name: s\ndescription: d\n{extra}"), fragment)

    def test_compatibility_too_long(self):
        self.assertInvalid(
            make_skill(self.root, "s", f"name: s\ndescription: d\ncompatibility: {'x' * 501}"), "maximum is 500"
        )

    # ---- metadata
    def test_metadata_must_be_mapping(self):
        self.assertInvalid(make_skill(self.root, "s", "name: s\ndescription: d\nmetadata: text"), "'metadata' must be a mapping")

    def test_metadata_values_must_be_strings(self):
        self.assertInvalid(
            make_skill(self.root, "s", "name: s\ndescription: d\nmetadata:\n  version: 1.0"), "must be a string, got float"
        )
        root = self.root / "b"
        root.mkdir()
        self.assertInvalid(
            make_skill(root, "s", "name: s\ndescription: d\nmetadata:\n  flag: yes"), "got bool"
        )

    # ---- unknown fields / YAML problems
    def test_unknown_field_rejected(self):
        # Other documented Claude Code fields are still out of scope: only disable-model-invocation is accepted.
        for index, field in enumerate(("user-invocable: false", "context: fork", "disable-model-invocation-x: true", "foo: 1")):
            with self.subTest(field=field):
                root = self.root / f"u{index}"
                root.mkdir()
                skill = make_skill(root, "s", f"name: s\ndescription: d\n{field}")
                self.assertInvalid(skill, "unknown frontmatter field")

    def test_disable_model_invocation_accepts_booleans_only(self):
        for index, value in enumerate(("true", "false", "True", "yes")):  # YAML booleans (PyYAML also reads yes/True)
            with self.subTest(value=value):
                root = self.root / f"ok{index}"
                root.mkdir()
                skill = make_skill(root, "s", f"name: s\ndescription: d\ndisable-model-invocation: {value}")
                self.assertEqual(vs.validate_skill(skill).errors, [])
        for index, value in enumerate(('"true"', "'false'", "1", "0", "null", "", "[true]", "maybe")):
            with self.subTest(value=value):
                root = self.root / f"bad{index}"
                root.mkdir()
                skill = make_skill(root, "s", f"name: s\ndescription: d\ndisable-model-invocation: {value}")
                self.assertInvalid(skill, "'disable-model-invocation' must be a boolean")
        # the field does not relax anything else
        root = self.root / "still"
        root.mkdir()
        self.assertInvalid(make_skill(root, "s", "name: s\ndisable-model-invocation: true"), "missing required field 'description'")

    def test_cli_exit_codes_with_the_field(self):
        good = make_skill(self.root, "g", "name: g\ndescription: d\ndisable-model-invocation: true")
        self.assertEqual(self.run_main([good])[0], 0)
        root = self.root / "b"
        root.mkdir()
        bad = make_skill(root, "b", 'name: b\ndescription: d\ndisable-model-invocation: "true"')
        self.assertEqual(self.run_main([bad])[0], 1)

    def test_only_the_pmc_entry_points_set_the_field(self):
        # Structure of this repository's frontmatter, not evidence about what the client does with it.
        import yaml
        found = {}
        for skill in vs.discover([REPO / "skills"]):
            text = (skill / "SKILL.md").read_text(encoding="utf-8")
            data = yaml.safe_load(text.split("---")[1])
            found[skill.name] = data.get("disable-model-invocation")
        self.assertEqual({k: v for k, v in found.items() if v is not None}, {"pmc": True, "handoff": True})

    def test_non_string_key_rejected(self):
        self.assertInvalid(make_skill(self.root, "s", "name: s\ndescription: d\nyes: 1"), "is not a string")

    def test_duplicate_keys_rejected(self):
        self.assertInvalid(make_skill(self.root, "s", "name: s\ndescription: a\ndescription: b"), "duplicate key 'description'")

    def test_malformed_yaml_is_a_controlled_error(self):
        self.assertInvalid(make_skill(self.root, "s", "name: [unclosed\ndescription: d"), "invalid YAML")

    def test_frontmatter_not_a_mapping(self):
        self.assertInvalid(make_skill(self.root, "s", "- a\n- b"), "must be a YAML mapping")

    def test_empty_frontmatter(self):
        self.assertInvalid(make_skill(self.root, "s", ""), "frontmatter is empty")

    def test_unsafe_yaml_tag_is_rejected_not_executed(self):
        fm = "name: s\ndescription: !!python/object/apply:os.system ['echo hi']"
        self.assertInvalid(make_skill(self.root, "s", fm), "invalid YAML")

    def test_missing_frontmatter_delimiters(self):
        skill = self.root / "s"
        skill.mkdir()
        (skill / "SKILL.md").write_text("no frontmatter here\n", encoding="utf-8")
        self.assertInvalid(skill, "must start with a '---'")
        other = self.root / "u"
        other.mkdir()
        (other / "SKILL.md").write_text("---\nname: u\ndescription: d\n", encoding="utf-8")
        self.assertInvalid(other, "not closed")

    def test_invalid_utf8(self):
        skill = self.root / "s"
        skill.mkdir()
        (skill / "SKILL.md").write_bytes(b"---\nname: s\ndescription: \xff\xfe\n---\nbody\n")
        self.assertInvalid(skill, "not valid UTF-8")

    def test_missing_skill_file_and_wrong_case(self):
        skill = self.root / "s"
        skill.mkdir()
        self.assertInvalid(skill, "missing SKILL.md")
        (skill / "skill.md").write_text("---\nname: s\ndescription: d\n---\nbody\n", encoding="utf-8")
        self.assertInvalid(skill, "missing SKILL.md")

    # ---- body
    def test_empty_body(self):
        self.assertInvalid(make_skill(self.root, "s", "name: s\ndescription: d", body="\n  \n"), "body")

    def test_long_file_is_only_a_warning(self):
        body = "line\n" * 600
        result = vs.validate_skill(make_skill(self.root, "s", "name: s\ndescription: d", body=body))
        self.assertEqual(result.errors, [])
        self.assertTrue(any("500 lines" in w for w in result.warnings))

    # ---- links
    def test_valid_local_reference(self):
        skill = make_skill(
            self.root, "s", "name: s\ndescription: d", body="See [ref](references/a.md#top).\n",
            extra={"references/a.md": "# A\n"},
        )
        self.assertEqual(vs.validate_skill(skill).errors, [])

    def test_missing_reference(self):
        skill = make_skill(self.root, "s", "name: s\ndescription: d", body="See [ref](references/gone.md).\n")
        self.assertInvalid(skill, "missing file")

    def test_reference_outside_skill_directory(self):
        (self.root / "secret.md").write_text("x", encoding="utf-8")
        skill = make_skill(self.root, "s", "name: s\ndescription: d", body="See [x](../secret.md).\n")
        self.assertInvalid(skill, "outside the skill directory")

    def test_absolute_reference_rejected(self):
        for target in ("/etc/passwd", "C:\\Windows\\win.ini", "C:/Windows/win.ini"):
            with self.subTest(target=target):
                root = self.root / f"a{abs(hash(target))}"
                root.mkdir()
                skill = make_skill(root, "s", "name: s\ndescription: d", body=f"See [x]({target}).\n")
                self.assertInvalid(skill, "absolute path")

    def test_external_anchor_and_code_links_are_ignored(self):
        body = (
            "[web](https://example.com/x) [mail](mailto:a@b.c) [anchor](#top)\n"
            "Inline `[no](missing.md)` and:\n```\n[no](also-missing.md)\n```\n"
        )
        self.assertEqual(vs.validate_skill(make_skill(self.root, "s", "name: s\ndescription: d", body=body)).errors, [])

    def test_reference_style_link_checked(self):
        skill = make_skill(self.root, "s", "name: s\ndescription: d", body="See [x][1].\n\n[1]: nothing.md\n")
        self.assertInvalid(skill, "missing file")

    def test_links_in_reference_files_are_checked_relative_to_that_file(self):
        skill = make_skill(
            self.root, "s", "name: s\ndescription: d",
            extra={"references/a.md": "[up](../SKILL.md) [bad](nope.md)\n"},
        )
        text = self.errors(skill)
        self.assertIn("nope.md", text)
        self.assertNotIn("SKILL.md' points", text)

    # ---- CLI
    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = vs.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_cli_exit_codes(self):
        make_skill(self.root, "good", "name: good\ndescription: d")
        self.assertEqual(self.run_main([self.root])[0], 0)
        make_skill(self.root, "bad", "name: wrong\ndescription: d")
        code, out, _ = self.run_main([self.root])
        self.assertEqual(code, 1)
        self.assertIn("ERROR", out)
        self.assertEqual(self.run_main([self.root / "missing"])[0], 2)
        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(self.run_main([empty])[0], 2)

    def test_cli_accepts_single_skill_directory(self):
        skill = make_skill(self.root, "one", "name: one\ndescription: d")
        self.assertEqual(self.run_main([skill])[0], 0)

    # ---- the project's own skills
    def test_repository_skills_are_valid(self):
        for skill in vs.discover([REPO / "skills"]):
            with self.subTest(skill=skill.name):
                result = vs.validate_skill(skill)
                self.assertEqual(result.errors, [])
                self.assertEqual(result.warnings, [])


if __name__ == "__main__":
    unittest.main()
