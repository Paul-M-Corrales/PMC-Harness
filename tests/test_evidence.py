"""Behavior tests for tools/evidence.py.

They use temporary directories and real, throwaway Git repositories. The tool
never runs the commands it records, and no real history is used as a fixture.
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import builtins
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import evidence  # noqa: E402

if evidence.vs is None:  # pragma: no cover - the project's dev environment has PyYAML
    raise unittest.SkipTest("validate_skills is not importable")
if shutil.which("git") is None:  # pragma: no cover
    raise unittest.SkipTest("git is not available")

SECRET = "TOPSECRETMARKER"


def norm(path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_cli(*argv):
    out = io.StringIO()
    with redirect_stdout(out):
        code = evidence.main(list(argv))
    return code, json.loads(out.getvalue())


def git_init(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True, capture_output=True)


def make_skill(root: Path, name: str) -> Path:
    skill = root / name
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\nSee [r](references/a.md).\n",
                                    encoding="utf-8")
    (skill / "references" / "a.md").write_text(f"# {name}\n", encoding="utf-8")
    return skill


class EvidenceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(os.path.realpath(self.tmp.name))  # no link among the ancestors of the fixtures
        self.root = self.base / "project"
        git_init(self.root)
        self.skills = self.base / "skills"
        for name in ("pmc", "handoff"):
            make_skill(self.skills, name)

    def init(self, topic="demo", extra=(), expect=0):
        code, result = run_cli("init", "--root", str(self.root), "--topic", topic, "--objective", "A test objective",
                               "--criterion", "First criterion", "--criterion", "Second criterion", *extra)
        self.assertEqual(code, expect, result)
        if expect in (0, 1):
            self.run_dir = Path(result["directory"])
        return result

    def add(self, check_id, criterion, status, *more, expect=0):
        code, result = run_cli("add-check", "--dir", str(self.run_dir), "--id", check_id, "--criterion", criterion,
                               "--status", status, *more)
        self.assertEqual(code, expect, result)
        return result

    def passing(self, check_id="c1", criterion="AC1", *more):
        return self.add(check_id, criterion, "pass", "--command", "tool --run", "--cwd", str(self.root),
                        "--expected", "OK", "--observed", "OK seen", "--exit-code", "0", *more)

    def record(self):
        return json.loads((self.run_dir / "evidence.json").read_text(encoding="utf-8"))

    def check(self, expect=None):
        code, result = run_cli("check", "--dir", str(self.run_dir))
        if expect is not None:
            self.assertEqual(code, expect, result)
        return result

    def exclude_text(self):
        return (self.root / ".git" / "info" / "exclude").read_text(encoding="utf-8")


class TopicTest(unittest.TestCase):
    def test_topic_rules_match_the_handoff_skill(self):
        for ok in ("demo", "a", "A1", "my-topic_2", "x" * 64):
            self.assertIsNone(evidence.valid_topic(ok), ok)
        for bad in ("", "x" * 65, "-lead", "_lead", "a.b", "a b", "a/b", "a\\b", "..", "c:x", "é", "con", "CON", "Nul",
                    "com1", "LPT9"):
            self.assertIsNotNone(evidence.valid_topic(bad), bad)


class InitTest(EvidenceCase):
    def test_creates_a_new_unique_ignored_folder_with_a_valid_record(self):
        result = self.init()
        self.assertTrue(result["complete"])
        self.assertEqual(result["steps"]["ignore_verification"]["status"], "ignored")
        self.assertEqual(self.run_dir.parent, self.root / ".handoff" / "evidence")
        self.assertTrue(self.run_dir.name.startswith("demo-"))
        record = self.record()
        self.assertEqual(record["schema_version"], evidence.SCHEMA_VERSION)
        self.assertTrue(evidence.parse_time(record["started_at"]))
        self.assertEqual([c["id"] for c in record["acceptance_criteria"]], ["AC1", "AC2"])
        self.assertEqual(record["environment"]["branch"], "main")
        self.assertEqual(record["environment"]["head"], "no commits yet")
        self.assertEqual(record["environment"]["model"], "unknown")
        self.assertEqual(record["environment"]["client"], "unknown")
        problems = self.check(1)["problems"]  # no checks yet: only the "criterion without a final check" rule applies
        self.assertEqual(len(problems), 2)
        self.assertTrue(all(p.startswith("criterion AC") for p in problems), problems)
        status = subprocess.run(["git", "status", "--short"], cwd=self.root, capture_output=True, text=True).stdout
        self.assertEqual(status.strip(), "")  # ignored: nothing appears in git status

    def test_head_is_recorded_when_there_are_commits(self):
        (self.root / "f.txt").write_text("x", encoding="utf-8")
        for cmd in (["add", "f.txt"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "m"]):
            subprocess.run(["git", *cmd], cwd=self.root, check=True, capture_output=True)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.root, capture_output=True, text=True).stdout.strip()
        self.init()
        self.assertEqual(self.record()["environment"]["head"], head)

    def test_each_run_gets_its_own_folder_and_an_earlier_run_is_never_touched(self):
        first = self.init()
        self.passing()
        first_dir, first_hash = self.run_dir, sha(self.run_dir / "evidence.json")
        second = self.init()
        self.assertNotEqual(first["directory"], second["directory"])
        self.assertEqual(sha(first_dir / "evidence.json"), first_hash)
        self.assertEqual(second["steps"]["exclude_line"], "already_present")
        self.assertEqual(self.exclude_text().count("/.handoff/"), 1)

    def test_a_name_collision_retries_and_never_reuses_an_existing_folder(self):
        real_mkdir = os.mkdir
        attempts = []

        def colliding(path, *args, **kwargs):
            if Path(path).parent.name == "evidence":
                attempts.append(path)
                if len(attempts) <= 3:
                    raise FileExistsError(path)
            return real_mkdir(path, *args, **kwargs)

        with mock.patch.object(evidence.os, "mkdir", colliding):
            self.init()
        self.assertEqual(len(attempts), 4)
        self.assertEqual(len(list((self.root / ".handoff" / "evidence").iterdir())), 1)

    def test_a_real_existing_run_folder_is_never_reused_or_modified(self):
        real_dt = evidence.dt

        class FixedDatetime(real_dt.datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = real_dt.datetime(2026, 1, 1, 12, 0, 0, tzinfo=real_dt.timezone.utc)
                return fixed if tz is not None else fixed.astimezone().replace(tzinfo=None)

        frozen = mock.Mock(datetime=FixedDatetime, timezone=real_dt.timezone)
        with mock.patch.object(evidence, "dt", frozen), mock.patch.object(evidence.secrets, "token_hex",
                                                                          return_value="aaaa"):
            first = self.init()
            first_hash = sha(self.run_dir / "evidence.json")
            self.assertTrue(first["directory"].endswith("demo-20260101T120000Z-aaaa"))
            code, result = run_cli("init", "--root", str(self.root), "--topic", "demo", "--objective", "again")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertIn("unused run name", result["error"])
        self.assertEqual(sha(self.run_dir / "evidence.json"), first_hash)
        self.assertEqual(len(list((self.root / ".handoff" / "evidence").iterdir())), 1)

    def test_when_every_name_collides_nothing_is_written_and_it_fails(self):
        real_mkdir = os.mkdir

        def always_taken(path, *args, **kwargs):
            if Path(path).parent.name == "evidence":
                raise FileExistsError(path)
            return real_mkdir(path, *args, **kwargs)

        with mock.patch.object(evidence.os, "mkdir", always_taken):
            code, result = run_cli("init", "--root", str(self.root), "--topic", "demo", "--objective", "x")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertFalse(result["ok"])
        self.assertEqual(list((self.root / ".handoff" / "evidence").iterdir()), [])

    def test_existing_exclude_lines_are_preserved_and_a_missing_newline_is_added(self):
        exclude = self.root / ".git" / "info" / "exclude"
        exclude.write_bytes(b"# mine\n*.log")  # no trailing newline
        self.init()
        self.assertEqual(exclude.read_bytes(), b"# mine\n*.log\n/.handoff/\n")

    def test_not_a_git_repository_writes_nothing(self):
        plain = self.base / "plain"
        plain.mkdir()
        code, result = run_cli("init", "--root", str(plain), "--topic", "demo", "--objective", "x")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertFalse((plain / ".handoff").exists())

    def test_a_subdirectory_is_not_the_repository_root(self):
        sub = self.root / "sub"
        sub.mkdir()
        code, result = run_cli("init", "--root", str(sub), "--topic", "demo", "--objective", "x")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertFalse((sub / ".handoff").exists())
        self.assertFalse((self.root / ".handoff").exists())

    def test_invalid_topic_is_rejected_not_cleaned(self):
        for topic in ("../x", "a b", "con"):
            code, _ = run_cli("init", "--root", str(self.root), "--topic", topic, "--objective", "x")
            self.assertEqual(code, evidence.EXIT_FAILED, topic)
        self.assertFalse((self.root / ".handoff").exists())

    def test_a_link_in_the_destination_path_fails_the_preflight_before_any_write(self):
        (self.root / ".handoff").mkdir()
        target = norm(self.root / ".handoff")
        real = evidence.vs.is_link
        exclude = self.root / ".git" / "info" / "exclude"
        before = exclude.read_bytes()
        with mock.patch.object(evidence.vs, "is_link", lambda p: norm(p) == target or real(p)):
            code, result = run_cli("init", "--root", str(self.root), "--topic", "demo", "--objective", "x")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertIn("symbolic link or junction", result["error"])
        self.assertFalse((self.root / ".handoff" / "evidence").exists())
        self.assertEqual(exclude.read_bytes(), before)

    def test_a_link_in_the_exclude_path_fails_the_preflight_before_any_write(self):
        target = norm(self.root / ".git" / "info")
        real = evidence.vs.is_link
        before = (self.root / ".git" / "info" / "exclude").read_bytes()
        with mock.patch.object(evidence.vs, "is_link", lambda p: norm(p) == target or real(p)):
            code, _ = run_cli("init", "--root", str(self.root), "--topic", "demo", "--objective", "x")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertFalse((self.root / ".handoff").exists())
        self.assertEqual((self.root / ".git" / "info" / "exclude").read_bytes(), before)

    def test_a_file_where_a_directory_is_needed_fails_the_preflight(self):
        (self.root / ".handoff").mkdir()
        (self.root / ".handoff" / "evidence").write_text("in the way", encoding="utf-8")
        code, result = run_cli("init", "--root", str(self.root), "--topic", "demo", "--objective", "x")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertIn("not a directory", result["error"])

    def test_not_ignored_is_reported_as_partial_and_nothing_is_deleted_or_staged(self):
        (self.root / ".gitignore").write_text("!/.handoff/\n", encoding="utf-8")  # a higher-precedence rule wins
        result = self.init(expect=1)
        self.assertFalse(result["complete"])
        self.assertEqual(result["steps"]["ignore_verification"]["status"], "not_ignored")
        self.assertIn("committed by mistake", result["note"])
        self.assertTrue((self.run_dir / "evidence.json").exists())
        staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(staged.stdout.strip(), "")
        self.assertEqual((self.root / ".gitignore").read_text(encoding="utf-8"), "!/.handoff/\n")

    def test_skill_hashes_come_from_the_installation_that_was_given(self):
        self.init(extra=["--installed-root", str(self.skills), "--skill", "pmc", "--skill", "handoff"])
        by_name = {s["name"]: s for s in self.record()["skills"]}
        self.assertEqual(by_name["pmc"]["status"], "hashed")
        self.assertEqual(by_name["pmc"]["files"]["SKILL.md"], sha(self.skills / "pmc" / "SKILL.md"))
        self.assertEqual(by_name["handoff"]["files"]["references/a.md"], sha(self.skills / "handoff" / "references" / "a.md"))
        self.assertEqual(by_name["pmc"]["installed_root"], str(self.skills))

    def test_skills_without_an_installed_root_or_not_installed_are_unavailable_not_invented(self):
        self.init(extra=["--skill", "pmc"])
        self.assertEqual(self.record()["skills"][0]["status"], "unavailable")
        self.init(extra=["--installed-root", str(self.skills), "--skill", "qa-browser"])
        entry = self.record()["skills"][0]
        self.assertEqual(entry["status"], "unavailable")
        self.assertNotIn("files", entry)

    def test_an_unknown_skill_name_is_refused(self):
        code, result = run_cli("init", "--root", str(self.root), "--topic", "demo", "--objective", "x",
                               "--installed-root", str(self.skills), "--skill", "not-a-pmc-skill")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertFalse((self.root / ".handoff" / "evidence").exists() and
                         any((self.root / ".handoff" / "evidence").iterdir()))

    def test_a_sensitive_file_inside_a_skill_is_not_read_and_the_skill_is_unavailable(self):
        secret_file = self.skills / "pmc" / "secret.md"
        secret_file.write_text(SECRET, encoding="utf-8")
        self.init(extra=["--installed-root", str(self.skills), "--skill", "pmc"])
        entry = self.record()["skills"][0]
        self.assertEqual(entry["status"], "unavailable")
        self.assertIn("secret.md", entry["sensitive"])
        self.assertNotIn(SECRET, (self.run_dir / "evidence.json").read_text(encoding="utf-8"))

    def test_the_environment_is_never_dumped(self):
        with mock.patch.dict(os.environ, {"PMC_TEST_SECRET_VARIABLE": SECRET}):
            self.init()
        self.assertNotIn(SECRET, (self.run_dir / "evidence.json").read_text(encoding="utf-8"))
        self.assertEqual(set(self.record()["environment"]),
                         {"cwd", "root", "branch", "head", "client", "client_version", "model", "tools"})

    def test_a_secret_looking_objective_is_refused_before_anything_is_created(self):
        code, result = run_cli("init", "--root", str(self.root), "--topic", "demo",
                               "--objective", "deploy with password=hunter2hunter2")
        self.assertEqual(code, evidence.EXIT_PARTIAL)
        self.assertFalse((self.root / ".handoff").exists())
        self.assertNotIn("hunter2", json.dumps(result))

    def test_missing_dependency_stops_with_exit_two_and_writes_nothing(self):
        with mock.patch.object(evidence, "vs", None), mock.patch.object(evidence.doctor, "VALIDATOR_ERROR", "ImportError: yaml"):
            code, result = run_cli("init", "--root", str(self.root), "--topic", "demo", "--objective", "x")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertIn("never installs", result["error"])
        self.assertFalse((self.root / ".handoff").exists())


class AddCheckTest(EvidenceCase):
    def setUp(self):
        super().setUp()
        self.init()

    def test_pass_is_only_for_executed_checks_with_everything_needed(self):
        base = ["--criterion", "AC1"]
        cases = {
            "no observed": ["--status", "pass", "--command", "t", "--expected", "OK", "--exit-code", "0"],
            "no exit code": ["--status", "pass", "--command", "t", "--expected", "OK", "--observed", "ok"],
            "no command or method": ["--status", "pass", "--expected", "OK", "--observed", "ok"],
            "no expected": ["--status", "pass", "--command", "t", "--observed", "ok", "--exit-code", "0"],
            "fail without observed": ["--status", "fail", "--command", "t", "--exit-code", "1"],
            "blocked without reason": ["--status", "blocked"],
            "not_run without reason": ["--status", "not_run"],
            "not_applicable without reason": ["--status", "not_applicable"],
        }
        for label, args in cases.items():
            with self.subTest(label):
                code, result = run_cli("add-check", "--dir", str(self.run_dir), "--id", "x", *base, *args)
                self.assertEqual(code, evidence.EXIT_PARTIAL, result)
        self.assertEqual(self.record()["checks"], [])

    def test_a_method_without_a_command_can_pass(self):
        self.add("m1", "AC1", "pass", "--method", "read and compared with the original", "--expected", "same text",
                 "--observed", "identical")
        self.assertEqual(self.record()["checks"][0]["status"], "pass")

    def test_not_run_blocked_and_not_applicable_are_recorded_with_their_reason(self):
        for index, status in enumerate(("blocked", "not_run", "not_applicable")):
            self.add(f"s{index}", "AC2", status, "--reason", f"because {status}")
        self.assertEqual([c["status"] for c in self.record()["checks"]], ["blocked", "not_run", "not_applicable"])

    def test_the_command_is_recorded_and_never_executed(self):
        marker = self.base / "marker.txt"
        with mock.patch.object(evidence.subprocess, "run", side_effect=AssertionError("must not run anything")):
            self.add("c1", "AC1", "pass", "--command", f'python -c "open(r\'{marker}\',\'w\')"', "--expected", "OK",
                     "--observed", "OK", "--exit-code", "0")
        self.assertFalse(marker.exists())
        self.assertIn("python -c", self.record()["checks"][0]["command"])

    def test_unknown_criterion_duplicate_id_and_bad_status_are_refused(self):
        self.passing("c1", "AC1")
        code, _ = run_cli("add-check", "--dir", str(self.run_dir), "--id", "c1", "--criterion", "AC1", "--status",
                          "not_run", "--reason", "r")
        self.assertEqual(code, evidence.EXIT_PARTIAL)
        code, _ = run_cli("add-check", "--dir", str(self.run_dir), "--id", "c9", "--criterion", "AC9", "--status",
                          "not_run", "--reason", "r")
        self.assertEqual(code, evidence.EXIT_PARTIAL)
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                evidence.main(["add-check", "--dir", str(self.run_dir), "--id", "c8", "--criterion", "AC1", "--status",
                               "success"])
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(len(self.record()["checks"]), 1)

    def test_a_selected_output_is_stored_with_its_hash_and_never_overwritten(self):
        self.passing("c1", "AC1", "--output-text", "Ran 3 tests\nOK")
        excerpt = self.base / "excerpt.txt"
        excerpt.write_text("second excerpt\n", encoding="utf-8")
        self.passing("c2", "AC2", "--output-file", str(excerpt))
        checks = self.record()["checks"]
        first, second = (self.run_dir / c["evidence_path"] for c in checks)
        self.assertNotEqual(first.name, second.name)
        self.assertEqual(checks[0]["output"]["sha256"], sha(first))
        self.assertEqual(checks[1]["output"]["sha256"], sha(second))
        self.assertEqual(first.read_text(encoding="utf-8"), "Ran 3 tests\nOK")
        self.assertEqual(sorted(p.name for p in (self.run_dir / "outputs").iterdir()), sorted([first.name, second.name]))

    def test_an_existing_output_name_is_never_overwritten_and_nothing_is_recorded(self):
        self.passing("c1", "AC1", "--output-text", "first output")
        existing = self.run_dir / self.record()["checks"][0]["evidence_path"]
        before_output, before_record = existing.read_bytes(), sha(self.run_dir / "evidence.json")
        with mock.patch.object(evidence, "next_output_name", return_value=existing.name):
            code, result = run_cli("add-check", "--dir", str(self.run_dir), "--id", "c2", "--criterion", "AC2",
                                   "--status", "pass", "--command", "t", "--expected", "OK", "--observed", "ok",
                                   "--exit-code", "0", "--output-text", "a different output")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertIn("never overwritten", result["error"])
        self.assertEqual(existing.read_bytes(), before_output)
        self.assertEqual(sha(self.run_dir / "evidence.json"), before_record)

    def test_output_text_is_not_echoed_back_on_stdout(self):
        result = self.passing("c1", "AC1", "--output-text", "plain harmless output line")
        self.assertNotIn("harmless", json.dumps(result))

    def test_text_that_looks_like_a_secret_is_refused_and_nothing_is_stored(self):
        samples = {
            "key block": "-----BEGIN RSA PRIVATE KEY-----\nabc",
            "aws": "id AKIAABCDEFGHIJKLMNOP here",
            "github": "ghp_" + "a" * 30,
            "bearer": "Authorization: Bearer abcdef123456",
            "assignment": "api_key = sk_live_12345",
            "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.sig",
            "env dump": "\n".join(f"VAR_{i}=value{i}" for i in range(10)),
        }
        before = sha(self.run_dir / "evidence.json")
        for label, text in samples.items():
            with self.subTest(label):
                code, result = run_cli("add-check", "--dir", str(self.run_dir), "--id", "s", "--criterion", "AC1",
                                       "--status", "pass", "--command", "t", "--expected", "OK", "--observed", "ok",
                                       "--exit-code", "0", "--output-text", text)
                self.assertEqual(code, evidence.EXIT_PARTIAL)
                self.assertIn("heuristic", result["error"])
                self.assertNotIn("abcdef123456", json.dumps(result))
        self.assertEqual(sha(self.run_dir / "evidence.json"), before)
        self.assertFalse((self.run_dir / "outputs").exists())

    def test_secret_shapes_in_the_command_or_observed_text_are_refused_too(self):
        for field, value in (("--command", "deploy --token=abcdef123456"), ("--observed", "password: hunter2xyz")):
            args = {"--command": "t", "--expected": "OK", "--observed": "ok", **{field: value}}
            code, _ = run_cli("add-check", "--dir", str(self.run_dir), "--id", "z", "--criterion", "AC1", "--status",
                              "pass", "--exit-code", "0", *[x for kv in args.items() for x in kv])
            self.assertEqual(code, evidence.EXIT_PARTIAL, field)
        self.assertEqual(self.record()["checks"], [])

    def test_oversized_binary_and_sensitive_named_outputs_are_refused_without_reading(self):
        big = self.base / "big.txt"
        big.write_bytes(b"x" * (evidence.MAX_OUTPUT_BYTES + 1))
        binary = self.base / "bin.dat"
        binary.write_bytes(b"\xff\xfe\x00\x01")
        sensitive = self.base / ".env"
        sensitive.write_text(SECRET, encoding="utf-8")
        link_dir = self.base / "credentials"
        link_dir.mkdir()
        (link_dir / "out.txt").write_text(SECRET, encoding="utf-8")
        for path in (big, binary, sensitive, link_dir / "out.txt"):
            with self.subTest(path=path.name):
                code, result = run_cli("add-check", "--dir", str(self.run_dir), "--id", "o", "--criterion", "AC1",
                                       "--status", "pass", "--command", "t", "--expected", "OK", "--observed", "ok",
                                       "--exit-code", "0", "--output-file", str(path))
                self.assertEqual(code, evidence.EXIT_PARTIAL)
                self.assertNotIn(SECRET, json.dumps(result))
        self.assertEqual(self.record()["checks"], [])

    def test_a_later_check_supersedes_an_earlier_one_and_only_the_final_counts(self):
        self.passing("before", "AC1", "--phase", "earlier")
        self.add("after", "AC1", "pass", "--command", "t", "--expected", "OK", "--observed", "ok", "--exit-code", "0",
                 "--supersedes", "before")
        checks = {c["id"]: c for c in self.record()["checks"]}
        self.assertEqual((checks["before"]["phase"], checks["before"]["superseded_by"]), ("earlier", "after"))
        self.assertEqual(checks["after"]["phase"], "final")
        code, _ = run_cli("add-check", "--dir", str(self.run_dir), "--id", "again", "--criterion", "AC1", "--status",
                          "not_run", "--reason", "r", "--supersedes", "before")
        self.assertEqual(code, evidence.EXIT_PARTIAL)

    def test_a_relevant_change_invalidates_a_passing_check_until_it_is_run_again(self):
        self.passing("c1", "AC1")
        self.add("c1-stale", "AC1", "not_run", "--reason", "app code changed after c1; not re-run", "--supersedes", "c1")
        self.add("c2", "AC2", "pass", "--method", "read", "--expected", "x", "--observed", "x")
        report = self.check(1)
        self.assertEqual({r["criterion"]: r["state"] for r in report["criteria"]}, {"AC1": "unverified", "AC2": "met"})
        self.assertEqual(report["outcome"], "partial")
        self.assertIn("criterion AC1 has no passing final check and is not declared unverified", report["problems"])
        run_cli("note", "--dir", str(self.run_dir), "--kind", "unverified", "--text", "AC1: not re-run after the change")
        self.assertTrue(self.check(0)["valid"])
        self.assertEqual(self.check()["outcome"], "partial")


class NoteTest(EvidenceCase):
    def setUp(self):
        super().setUp()
        self.init()

    def note(self, kind, text, *more, expect=0):
        code, result = run_cli("note", "--dir", str(self.run_dir), "--kind", kind, "--text", text, *more)
        self.assertEqual(code, expect, result)
        return result

    def test_each_kind_goes_to_its_own_list(self):
        self.note("observation", "the agent saw X")
        self.note("historical", "tests passed last week", "--source", "reported by the user in chat")
        self.note("unverified", "AC2: not checked")
        self.note("pending", "update the docs")
        self.note("decision", "kept the old format")
        self.note("file_created", "src/new.py")
        self.note("file_modified", "src\\old.py")
        self.note("partial", "removed a token from the build log")
        record = self.record()
        self.assertEqual(record["observations"], ["the agent saw X"])
        self.assertEqual(record["historical"][0]["source"], "reported by the user in chat")
        self.assertEqual(record["files"], {"created": ["src/new.py"], "modified": ["src/old.py"]})
        self.assertTrue(record["evidence_partial"])
        self.assertEqual(record["partial_reasons"], ["removed a token from the build log"])
        self.assertEqual(record["checks"], [])  # notes are never checks

    def test_historical_data_needs_a_source_and_files_must_be_safe_relative_paths(self):
        self.note("historical", "something reported", expect=evidence.EXIT_PARTIAL)
        for bad in ("/etc/passwd", "C:\\x\\y", "../outside", "a/../../b", ".env", "config/credentials.json"):
            with self.subTest(bad=bad):
                self.note("file_modified", bad, expect=evidence.EXIT_PARTIAL)
        self.assertEqual(self.record()["files"], {"created": [], "modified": []})

    def test_secret_looking_notes_are_refused(self):
        self.note("observation", "token=abcdef123456", expect=evidence.EXIT_PARTIAL)
        self.assertEqual(self.record()["observations"], [])


class FinishAndCheckTest(EvidenceCase):
    def setUp(self):
        super().setUp()
        self.init()

    def test_all_criteria_met_gives_that_outcome_and_a_closed_record(self):
        self.passing("c1", "AC1")
        self.passing("c2", "AC2", "--output-text", "OK")
        code, report = run_cli("finish", "--dir", str(self.run_dir), "--review", "self", "--review-note", "same agent",
                               "--cycles-used", "1")
        self.assertEqual(code, 0, report)
        self.assertEqual((report["valid"], report["outcome"]), (True, "all_criteria_met"))
        record = self.record()
        self.assertTrue(evidence.parse_time(record["ended_at"]))
        self.assertEqual((record["review"]["kind"], record["cycles_used"]), ("self", 1))
        self.assertEqual(record["summary"]["outcome"], "all_criteria_met")

    def test_cycles_used_stays_unknown_unless_given_and_is_never_turned_into_zero(self):
        run_cli("finish", "--dir", str(self.run_dir))
        self.assertEqual(self.record()["cycles_used"], "unknown")
        code, _ = run_cli("finish", "--dir", str(self.run_dir), "--cycles-used", "-1")
        self.assertEqual(code, evidence.EXIT_PARTIAL)

    def test_a_failing_final_check_is_a_failed_outcome(self):
        self.add("c1", "AC1", "fail", "--command", "t", "--observed", "3 failures", "--exit-code", "1")
        self.passing("c2", "AC2")
        report = self.check()
        self.assertEqual(report["outcome"], "failed")
        self.assertEqual({r["criterion"]: r["state"] for r in report["criteria"]}["AC1"], "failed")

    def test_criteria_without_checks_must_be_declared_unverified(self):
        report = self.check(1)
        self.assertEqual(len(report["problems"]), 2)
        for cid in ("AC1", "AC2"):
            run_cli("note", "--dir", str(self.run_dir), "--kind", "unverified", "--text", f"{cid}: nothing was run")
        report = self.check(0)
        self.assertEqual((report["valid"], report["outcome"]), (True, "partial"))

    def test_not_applicable_needs_a_reason_and_leaves_the_outcome_partial(self):
        # A not_applicable criterion was not met: the record can be valid, the outcome is still partial.
        self.passing("c1", "AC1")
        self.add("c2", "AC2", "not_applicable", "--reason", "no UI in this change")
        report = self.check(0)
        self.assertTrue(report["valid"])
        self.assertEqual(report["outcome"], "partial")
        self.assertEqual({r["criterion"]: r["state"] for r in report["criteria"]},
                         {"AC1": "met", "AC2": "not_applicable"})

    def test_check_reads_only(self):
        self.passing("c1", "AC1", "--output-text", "OK")
        before = {p: sha(p) for p in self.run_dir.rglob("*") if p.is_file()}
        self.check()
        self.assertEqual({p: sha(p) for p in self.run_dir.rglob("*") if p.is_file()}, before)

    def test_a_changed_output_file_is_detected(self):
        self.passing("c1", "AC1", "--output-text", "OK")
        output = self.run_dir / self.record()["checks"][0]["evidence_path"]
        output.write_text("OK, edited later", encoding="utf-8")
        report = self.check(1)
        self.assertTrue(any("no longer matches" in p for p in report["problems"]))

    def test_a_hand_edited_record_that_breaks_the_rules_is_detected(self):
        self.passing("c1", "AC1")
        path = self.run_dir / "evidence.json"
        original = path.read_text(encoding="utf-8")
        edits = {
            "invented status": lambda r: r["checks"][0].__setitem__("status", "success"),
            "pass without exit code": lambda r: r["checks"][0].__setitem__("exit_code", None),
            "pass without observed": lambda r: r["checks"][0].__setitem__("observed", ""),
            "naive timestamp": lambda r: r.__setitem__("started_at", "2026-01-01T10:00:00"),
            "unknown criterion": lambda r: r["checks"][0].__setitem__("criterion", "AC9"),
            "wrong schema": lambda r: r.__setitem__("schema_version", 2),
            "superseded but final": lambda r: r["checks"][0].__setitem__("superseded_by", "c1"),
        }
        for label, edit in edits.items():
            with self.subTest(label):
                record = json.loads(original)
                edit(record)
                path.write_text(json.dumps(record), encoding="utf-8")
                self.assertFalse(self.check(1)["valid"], label)
        path.write_text(original, encoding="utf-8")


class ExternalReviewRegressionTest(EvidenceCase):
    """Three defects found by the external review; each test failed before the correction."""

    def setUp(self):
        super().setUp()
        self.init()

    def many(self, count=10):
        extra = []
        for i in range(3, count + 1):
            extra += ["--criterion", f"Criterion number {i}"]
        self.init(topic="many", extra=extra)

    def declare(self, text):
        code, result = run_cli("note", "--dir", str(self.run_dir), "--kind", "unverified", "--text", text)
        self.assertEqual(code, 0, result)

    def record_bytes(self):
        return (self.run_dir / "evidence.json").read_bytes()

    # A. exact identifiers -------------------------------------------------------------------------------
    def test_a_note_about_ac10_does_not_declare_ac1_unverified(self):
        self.many()
        for cid in [f"AC{i}" for i in range(2, 11) if i != 10]:
            self.declare(f"{cid}: not run")
        self.declare("AC10: not run")
        problems = self.check(1)["problems"]
        self.assertIn("criterion AC1 has no passing final check and is not declared unverified", problems)
        self.assertFalse(any("AC10" in p for p in problems), problems)

    def test_a_note_about_ac1_does_not_declare_ac10_unverified(self):
        self.many()
        for i in range(1, 10):
            self.declare(f"AC{i}: not run")
        problems = self.check(1)["problems"]
        self.assertEqual(problems, ["criterion AC10 has no passing final check and is not declared unverified"])

    def test_documented_note_formats_declare_the_exact_criterion(self):
        self.many()
        texts = ["AC1: not re-run", "AC2 - not re-run", "AC3. not re-run", "  AC4 not re-run", "AC5", "AC6:not run",
                 "AC7; not run", "AC8, not run", "AC9\tnot run", "AC10: not run"]
        for text in texts:
            self.declare(text)
        report = self.check(0)
        self.assertTrue(report["valid"], report["problems"])
        self.assertEqual(report["outcome"], "partial")

    def test_a_mention_inside_a_note_about_another_criterion_declares_nothing(self):
        self.declare("AC2: not run, unlike AC1")
        self.declare("see AC1 for context")
        self.assertEqual(self.check(1)["problems"],
                         ["criterion AC1 has no passing final check and is not declared unverified"])

    # B. compliance --------------------------------------------------------------------------------------
    def test_only_not_applicable_final_checks_are_not_all_criteria_met(self):
        self.add("n1", "AC1", "not_applicable", "--reason", "no UI")
        self.add("n2", "AC2", "not_applicable", "--reason", "no API")
        report = self.check(0)
        self.assertTrue(report["valid"])
        self.assertEqual(report["outcome"], "partial")
        self.assertEqual([r["state"] for r in report["criteria"]], ["not_applicable", "not_applicable"])
        code, closed = run_cli("finish", "--dir", str(self.run_dir))
        self.assertEqual((code, closed["valid"], closed["outcome"]), (0, True, "partial"))
        self.assertEqual(self.record()["summary"]["outcome"], "partial")

    def test_every_criterion_with_a_passing_final_check_is_still_all_criteria_met(self):
        self.passing("c1", "AC1")
        self.passing("c2", "AC2")
        self.assertEqual(self.check(0)["outcome"], "all_criteria_met")

    def test_failures_and_replacements_stay_in_the_history_after_the_correction(self):
        self.add("bad", "AC1", "fail", "--command", "t", "--observed", "1 failure", "--exit-code", "1")
        self.add("good", "AC1", "pass", "--command", "t", "--expected", "OK", "--observed", "ok", "--exit-code", "0",
                 "--supersedes", "bad")
        self.passing("c2", "AC2")
        report = run_cli("finish", "--dir", str(self.run_dir))[1]
        self.assertEqual(report["outcome"], "all_criteria_met")
        checks = {c["id"]: c for c in self.record()["checks"]}
        self.assertEqual((checks["bad"]["status"], checks["bad"]["phase"], checks["bad"]["superseded_by"]),
                         ("fail", "earlier", "good"))
        self.assertEqual(checks["good"]["supersedes"], "bad")
        self.assertEqual(report["stale_earlier_checks"], ["bad"])

    # C. replacements stay inside one criterion ------------------------------------------------------------
    def test_supersedes_across_criteria_is_refused_without_touching_the_record(self):
        self.passing("c1", "AC1")
        before = self.record_bytes()
        files = sorted(p.name for p in self.run_dir.rglob("*"))
        code, result = run_cli("add-check", "--dir", str(self.run_dir), "--id", "c2", "--criterion", "AC2",
                               "--status", "pass", "--command", "t", "--expected", "OK", "--observed", "ok",
                               "--exit-code", "0", "--output-text", "stored output", "--supersedes", "c1")
        self.assertEqual(code, evidence.EXIT_PARTIAL, result)
        self.assertIn("same criterion", json.dumps(result))
        self.assertEqual(self.record_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.run_dir.rglob("*")), files)  # no output file was stored

    def test_supersedes_within_the_same_criterion_still_works(self):
        self.passing("c1", "AC1")
        self.add("c1b", "AC1", "not_run", "--reason", "code changed", "--supersedes", "c1")
        checks = {c["id"]: c for c in self.record()["checks"]}
        self.assertEqual((checks["c1"]["superseded_by"], checks["c1"]["phase"]), ("c1b", "earlier"))

    def test_check_detects_a_cross_criterion_replacement_in_an_existing_record(self):
        self.passing("c1", "AC1")
        self.passing("c2", "AC2")
        path = self.run_dir / "evidence.json"
        original = path.read_text(encoding="utf-8")
        for label, edit in {
            "superseded_by points to another criterion": lambda r: (
                r["checks"][0].update(superseded_by="c2", phase="earlier")),
            "supersedes points to another criterion": lambda r: r["checks"][1].update(supersedes="c1"),
            "supersedes points to an unknown check": lambda r: r["checks"][1].update(supersedes="ghost"),
        }.items():
            with self.subTest(label):
                record = json.loads(original)
                edit(record)
                path.write_text(json.dumps(record), encoding="utf-8")
                report = self.check(1)
                self.assertFalse(report["valid"], label)
                self.assertTrue(any("same criterion" in p or "unknown check" in p for p in report["problems"]), report)
        path.write_text(original, encoding="utf-8")
        self.assertTrue(self.check(0)["valid"])


class RunFolderTest(EvidenceCase):
    def test_commands_only_accept_folders_under_handoff_evidence(self):
        self.init()
        elsewhere = self.base / "elsewhere"
        shutil.copytree(self.run_dir, elsewhere)
        for command in (["check"], ["note", "--kind", "observation", "--text", "x"]):
            code, result = run_cli(command[0], "--dir", str(elsewhere), *command[1:])
            self.assertEqual(code, evidence.EXIT_FAILED, result)
        self.assertEqual(self.record()["observations"], [])

    def test_a_linked_run_folder_is_refused_without_reading_it(self):
        self.init()
        target = norm(self.run_dir)
        real = evidence.vs.is_link
        with mock.patch.object(evidence.vs, "is_link", lambda p: norm(p) == target or real(p)):
            code, result = run_cli("check", "--dir", str(self.run_dir))
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertIn("symbolic link or junction", result["error"])


class OutputFormatTest(EvidenceCase):
    def test_every_command_prints_exactly_one_json_object(self):
        out = io.StringIO()
        with redirect_stdout(out):
            evidence.main(["init", "--root", str(self.root), "--topic", "demo", "--objective", "x"])
        parsed = json.loads(out.getvalue())
        self.assertTrue(parsed["ok"])
        self.assertTrue(out.getvalue().endswith("}\n"))

    def test_invalid_arguments_exit_two(self):
        for argv in ([], ["init"], ["bogus"], ["init", "--root", "x", "--topic", "t"]):
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    evidence.main(argv)
                self.assertEqual(caught.exception.code, 2)


def make_dir_link(link: Path, target: Path, kind: str):
    """Create a real directory link of the given kind. Returns None on success, else why it could not be made."""
    if kind == "symlink":
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            return f"{exc.__class__.__name__}: {exc}"
        return None
    if os.name != "nt":
        return "junctions exist only on Windows"
    done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    return None if done.returncode == 0 and link.exists() else "mklink /J failed"


def remove_dir_link(link: Path) -> None:
    """Remove the link itself, never its target."""
    try:
        os.unlink(link)
    except OSError:
        os.rmdir(link)


class Recorder:
    """Records paths opened, listed or read."""

    def __init__(self):
        self.paths: list[str] = []
        self._stack = ExitStack()

    def _wrap(self, original):
        def wrapper(*args, **kwargs):
            target = args[0] if args else kwargs.get("file", kwargs.get("path"))
            if target is not None and not isinstance(target, int):
                self.paths.append(norm(target))
            return original(*args, **kwargs)

        return wrapper

    def __enter__(self):
        for owner, name in ((builtins, "open"), (io, "open"), (os, "scandir"), (os, "listdir")):
            self._stack.enter_context(mock.patch.object(owner, name, self._wrap(getattr(owner, name))))
        for name in ("read_text", "read_bytes"):
            self._stack.enter_context(mock.patch.object(Path, name, self._wrap(getattr(Path, name))))
        return self

    def __exit__(self, *exc):
        self._stack.close()

    def touched(self, forbidden) -> list[str]:
        bad = []
        for seen in self.paths:
            for item in forbidden:
                item = norm(item)
                if seen == item or seen.startswith(item + os.sep):
                    bad.append(seen)
        return bad


class LinkedDestinationsTest(EvidenceCase):
    """Links in the path of outputs/, of an --output-file or of the exclude file are rejected before any access.

    Real symbolic links and Windows junctions are used where the environment can create them; a kind that cannot be
    created is reported as a skipped subtest, never as executed. The *_by_mock tests cover the same rules everywhere.
    """

    KINDS = ("symlink", "junction")

    def setUp(self):
        super().setUp()
        self.init()
        self.external = self.base / "external"
        self.external.mkdir()
        self.record_path = self.run_dir / "evidence.json"

    def request_with_output(self, check_id="x", *extra):
        return run_cli("add-check", "--dir", str(self.run_dir), "--id", check_id, "--criterion", "AC1", "--status",
                       "pass", "--command", "t", "--expected", "OK", "--observed", "ok", "--exit-code", "0", *extra)

    # ---- outputs/ replaced by a link --------------------------------------------------------------------------
    def test_outputs_replaced_by_a_link_gets_no_external_write_and_the_record_stays_intact(self):
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                link = self.run_dir / "outputs"
                reason = make_dir_link(link, self.external, kind)
                if reason:
                    self.skipTest(f"{kind} could not be created here: {reason}")
                try:
                    before = sha(self.record_path)
                    code, result = self.request_with_output("x", "--output-text", "an extract")
                    self.assertEqual(code, evidence.EXIT_FAILED, result)
                    self.assertIn("symbolic link or junction", result["error"])
                    self.assertEqual(list(self.external.iterdir()), [])
                    self.assertEqual(sha(self.record_path), before)
                finally:
                    remove_dir_link(link)

    def test_check_and_finish_refuse_a_linked_outputs_folder_before_reading_any_extract(self):
        self.passing("c1", "AC1", "--output-text", "the real extract")
        real = self.run_dir / "outputs"
        aside = self.run_dir / "outputs-aside"
        (self.external / "01-c1.txt").write_text("PLAINMARKER", encoding="utf-8")
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                real.rename(aside)
                reason = make_dir_link(real, self.external, kind)
                if reason:
                    aside.rename(real)
                    self.skipTest(f"{kind} could not be created here: {reason}")
                try:
                    before = sha(self.record_path)
                    for command in ("check", "finish"):
                        with Recorder() as rec:
                            code, result = run_cli(command, "--dir", str(self.run_dir))
                        self.assertEqual(code, evidence.EXIT_FAILED, (command, result))
                        self.assertIn("before reading any extract", result["error"])
                        self.assertEqual(rec.touched([self.external, real]), [], command)
                    self.assertEqual(sha(self.record_path), before)
                    self.assertIsNone(self.record()["ended_at"])
                finally:
                    remove_dir_link(real)
                    aside.rename(real)

    # ---- an ancestor of --output-file is a link ---------------------------------------------------------------
    def test_a_linked_ancestor_of_an_output_file_is_rejected_before_reading_it(self):
        (self.external / "excerpt.txt").write_text("PLAINMARKER", encoding="utf-8")
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                link = self.base / f"linked-{kind}"
                reason = make_dir_link(link, self.external, kind)
                if reason:
                    self.skipTest(f"{kind} could not be created here: {reason}")
                try:
                    before = sha(self.record_path)
                    with Recorder() as rec:
                        code, result = self.request_with_output("x", "--output-file", str(link / "excerpt.txt"))
                    self.assertEqual(code, evidence.EXIT_PARTIAL, result)
                    self.assertIn("reached through a link", result["error"])
                    self.assertEqual(rec.touched([link, self.external]), [])
                    self.assertNotIn("PLAINMARKER", json.dumps(result))
                    self.assertFalse((self.run_dir / "outputs").exists())
                    self.assertEqual(sha(self.record_path), before)
                finally:
                    remove_dir_link(link)

    # ---- the same rules, simulated (they run everywhere) ------------------------------------------------------
    def flag_as_links(self, *paths):
        targets = {norm(p) for p in paths}
        real = evidence.vs.is_link
        return mock.patch.object(evidence.vs, "is_link", lambda p: norm(p) in targets or real(p))

    def test_outputs_as_a_link_is_refused_for_add_check_check_and_finish_by_mock(self):
        self.passing("c1", "AC1", "--output-text", "an extract")
        outputs = self.run_dir / "outputs"
        before_files = sorted(p.name for p in outputs.iterdir())
        before = sha(self.record_path)
        with self.flag_as_links(outputs), Recorder() as rec:
            code, result = self.request_with_output("c2", "--output-text", "another extract")
            self.assertEqual(code, evidence.EXIT_FAILED, result)
            for command in ("check", "finish"):
                code, result = run_cli(command, "--dir", str(self.run_dir))
                self.assertEqual(code, evidence.EXIT_FAILED, command)
        self.assertEqual(rec.touched([outputs]), [])
        self.assertEqual(sorted(p.name for p in outputs.iterdir()), before_files)
        self.assertEqual(sha(self.record_path), before)

    def test_analyse_itself_never_reads_extracts_through_a_linked_outputs_folder(self):
        self.passing("c1", "AC1", "--output-text", "an extract")
        outputs = self.run_dir / "outputs"
        record = self.record()
        with self.flag_as_links(outputs), Recorder() as rec:
            report = evidence.analyse(self.run_dir, record)
        self.assertFalse(report["valid"])
        self.assertTrue(any(p.startswith("outputs/ was not read") for p in report["problems"]), report["problems"])
        self.assertEqual(rec.touched([outputs]), [])

    def test_a_linked_component_above_outputs_is_refused_by_mock(self):
        self.passing("c1", "AC1", "--output-text", "an extract")
        for flagged in (self.run_dir, self.run_dir.parent, self.run_dir.parent.parent):
            with self.subTest(flagged=flagged.name), self.flag_as_links(flagged), Recorder() as rec:
                code, _ = run_cli("check", "--dir", str(self.run_dir))
                self.assertEqual(code, evidence.EXIT_FAILED)
                self.assertEqual(rec.touched([self.run_dir / "outputs"]), [])

    def test_outputs_that_is_a_file_is_refused(self):
        (self.run_dir / "outputs").write_text("in the way", encoding="utf-8")
        code, result = self.request_with_output("x", "--output-text", "an extract")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertIn("not a directory", result["error"])

    def test_every_ancestor_of_an_output_file_is_checked_not_just_the_parent_by_mock(self):
        nested = self.base / "a" / "b" / "c"
        nested.mkdir(parents=True)
        excerpt = nested / "excerpt.txt"
        excerpt.write_text("PLAINMARKER", encoding="utf-8")
        for flagged in (nested, nested.parent, nested.parent.parent, self.base):
            with self.subTest(flagged=str(flagged)), self.flag_as_links(flagged), Recorder() as rec:
                code, result = self.request_with_output("x", "--output-file", str(excerpt))
                self.assertEqual(code, evidence.EXIT_PARTIAL, result)
                self.assertIn("reached through a link", result["error"])
                self.assertEqual(rec.touched([excerpt]), [])
        self.assertEqual(self.record()["checks"], [])
        code, _ = self.request_with_output("ok", "--output-file", str(excerpt))  # no link: the legitimate case works
        self.assertEqual(code, 0)

    def test_every_ancestor_of_the_exclude_file_and_the_root_is_checked_by_mock(self):
        fresh = self.base / "fresh"
        git_init(fresh)
        exclude = fresh / ".git" / "info" / "exclude"
        before = exclude.read_bytes()
        for flagged in (fresh / ".git" / "info", fresh / ".git", fresh, self.base):
            with self.subTest(flagged=str(flagged.relative_to(self.base)) or "base"), self.flag_as_links(flagged):
                code, result = run_cli("init", "--root", str(fresh), "--topic", "demo", "--objective", "x")
                self.assertEqual(code, evidence.EXIT_FAILED, result)
                # a linked root is refused even earlier, with its own message; every other level by the preflight
                self.assertTrue("symbolic link or junction" in result["error"] or
                                "not an ordinary directory" in result["error"], result)
                self.assertFalse((fresh / ".handoff").exists())
                self.assertEqual(exclude.read_bytes(), before)


class MetadataFilterTest(EvidenceCase):
    """Client, version, model, --tool and the other persisted texts get the same heuristic as every other text."""

    def init_with(self, *extra):
        return run_cli("init", "--root", str(self.root), "--topic", "demo", "--objective", "x", *extra)

    def test_secret_looking_metadata_is_refused_before_anything_is_created_or_modified(self):
        exclude = self.root / ".git" / "info" / "exclude"
        before = exclude.read_bytes()
        samples = {
            "--client": "token=abcdef123456",
            "--client-version": "api_key: sk_live_abcdef",
            "--model": "password=hunter2hunter2",
            "--tool": "deploy=ghp_" + "a" * 30,
            "--installed-root": str(self.skills / "token=abcdef123456"),
        }
        for flag, value in samples.items():
            with self.subTest(flag=flag):
                code, result = self.init_with(flag, value)
                self.assertEqual(code, evidence.EXIT_PARTIAL, result)
                self.assertIn("heuristic", result["error"])
                self.assertNotIn("abcdef123456", json.dumps(result))
                self.assertNotIn("hunter2", json.dumps(result))
                self.assertFalse((self.root / ".handoff").exists())
                self.assertEqual(exclude.read_bytes(), before)

    def test_a_malformed_tool_is_refused(self):
        code, _ = self.init_with("--tool", "no-version")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertFalse((self.root / ".handoff").exists())

    def test_legitimate_metadata_is_kept_as_given(self):
        code, result = self.init_with("--client", "claude-code", "--client-version", "2.1.3", "--model",
                                      "claude-sonnet-5-5", "--tool", "agent-browser=0.41.2", "--tool", "node=24.0.0")
        self.assertEqual(code, 0, result)
        environment = json.loads((Path(result["directory"]) / "evidence.json").read_text(encoding="utf-8"))["environment"]
        self.assertEqual((environment["client"], environment["client_version"], environment["model"]),
                         ("claude-code", "2.1.3", "claude-sonnet-5-5"))
        self.assertEqual(environment["tools"]["agent-browser"], "0.41.2")
        self.assertEqual(environment["tools"]["node"], "24.0.0")


class PackagedEvidenceTest(EvidenceCase):
    """Run the copy packaged inside pmc, from another directory, as an installed pmc would."""

    REPO = Path(__file__).resolve().parent.parent

    def setUp(self):
        super().setUp()
        self.scripts = self.base / "installed" / "pmc" / "scripts"
        shutil.copytree(self.REPO / "skills" / "pmc" / "scripts", self.scripts)
        self.elsewhere = self.base / "elsewhere"
        self.elsewhere.mkdir()

    def run_script(self, *args):
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONSTARTUP")}
        done = subprocess.run([sys.executable, "-B", str(self.scripts / "evidence.py"), *args], cwd=self.elsewhere,
                              capture_output=True, text=True, timeout=60, env=env)
        return done.returncode, (json.loads(done.stdout) if done.stdout.strip() else {}), done.stderr

    def test_the_packaged_tool_runs_from_another_directory_without_the_checkout(self):
        (self.elsewhere / "doctor.py").write_text("raise SystemExit('the working directory must not be used')\n")
        code, result, stderr = self.run_script("init", "--root", str(self.root), "--topic", "pkg", "--objective", "x",
                                               "--criterion", "c", "--installed-root", str(self.skills),
                                               "--skill", "pmc")
        self.assertEqual((code, stderr), (0, ""), result)
        run = result["directory"]
        code, report, _ = self.run_script("check", "--dir", run)
        self.assertEqual(code, 1)  # the criterion is not met and not declared yet: reported, not hidden
        self.assertEqual(sorted(os.listdir(self.scripts)), sorted(["doctor.py", "evidence.py", "runstate.py", "validate_skills.py", "workspace_probe.py"]))

    def test_without_pyyaml_the_packaged_tool_stops_with_exit_two_and_writes_nothing(self):
        (self.scripts / "yaml.py").write_text("raise ImportError('blocked for this test')\n", encoding="utf-8")
        code, result, _ = self.run_script("init", "--root", str(self.root), "--topic", "pkg", "--objective", "x")
        self.assertEqual(code, evidence.EXIT_FAILED)
        self.assertIn("never installs", result["error"])
        self.assertFalse((self.root / ".handoff").exists())


class NothingElseIsTouchedTest(EvidenceCase):
    def test_only_handoff_evidence_and_the_local_exclude_change(self):
        (self.root / "app.py").write_text("print('hi')\n", encoding="utf-8")
        before = {p.relative_to(self.root).as_posix(): sha(p) for p in self.root.rglob("*")
                  if p.is_file() and ".git" not in p.relative_to(self.root).parts}
        self.init()
        self.passing("c1", "AC1", "--output-text", "OK")
        run_cli("finish", "--dir", str(self.run_dir))
        after = {p.relative_to(self.root).as_posix(): sha(p) for p in self.root.rglob("*")
                 if p.is_file() and ".git" not in p.relative_to(self.root).parts}
        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        self.assertTrue(changed)
        self.assertTrue(all(k.startswith(".handoff/evidence/") for k in changed), changed)
        self.assertEqual(self.exclude_text().count("/.handoff/"), 1)


if __name__ == "__main__":
    unittest.main()
