"""Behavior tests for tools/compare_eval.py and the three comparison cases.

Everything happens in temporary folders. The "solutions" below are controlled test inputs written for these tests
(a correct one per case and deliberately flawed variants); none of them is a model result, and the records used for
``summarize`` are example data. No model, network or personal configuration is involved.
"""
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import compare_eval as ce  # noqa: E402

CASES = ce.CASE_ORDER


def reference(case_id: str, rel: str) -> str:
    return (ce.EVALUATION_DIR / case_id / "reference" / "correct" / rel).read_text(encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(os.path.realpath(self.tmp.name))
        self.count = 0

    def prepare(self, case_id, label=None):
        self.count += 1
        root = self.base / f"{case_id}-{label or self.count}"
        info = ce.prepare(case_id, root)
        return root, info

    def write(self, root, rel, text):
        path = root / "work" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def evaluate(self, case_id, root):
        result = ce.check(case_id, root, sys.executable)
        return {k: v["status"] for k, v in result["criteria"].items()}, result

    def failing(self, case_id, root):
        statuses, result = self.evaluate(case_id, root)
        return {k for k, v in statuses.items() if v == "fail"}, statuses, result

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ce.main(list(args))
        return code, out.getvalue(), err.getvalue()


class ScheduleTest(Base):
    def test_the_schedule_is_balanced_and_the_stored_file_follows_the_rule(self):
        built = ce.build_schedule()
        self.assertEqual(ce.validate_schedule(built), [])
        self.assertEqual(len(built["runs"]), 12)
        for case_id in CASES:
            for treatment in ce.TREATMENTS:
                self.assertEqual(sum(1 for r in built["runs"] if r["case_id"] == case_id and r["treatment"] == treatment), 2)
        self.assertEqual(json.loads(ce.SCHEDULE_PATH.read_text(encoding="utf-8")), built)
        code, out, _ = self.cli("schedule", "--check")
        self.assertEqual((code, out.strip()), (0, "schedule OK"))

    def test_a_pair_is_never_split_and_the_second_repetition_mirrors_the_first(self):
        runs = ce.build_schedule()["runs"]
        for index in range(0, 12, 2):
            self.assertEqual(runs[index]["case_id"], runs[index + 1]["case_id"])
            self.assertEqual(runs[index]["repetition"], runs[index + 1]["repetition"])
            self.assertNotEqual(runs[index]["treatment"], runs[index + 1]["treatment"])
        for index in range(6):
            self.assertNotEqual(runs[index]["treatment"], runs[index + 6]["treatment"])

    def test_an_unbalanced_or_incomplete_schedule_is_rejected(self):
        broken = ce.build_schedule()
        broken["runs"][0]["treatment"], broken["runs"][1]["treatment"] = "B", "A"
        self.assertTrue(ce.validate_schedule(broken))
        short = ce.build_schedule()
        short["runs"].pop()
        self.assertTrue(ce.validate_schedule(short))
        duplicate = ce.build_schedule()
        duplicate["runs"][1] = dict(duplicate["runs"][0], run_id="r02")
        self.assertTrue(ce.validate_schedule(duplicate))

    def test_the_stored_schedule_is_never_rewritten(self):
        code, _, err = self.cli("schedule", "--write")
        self.assertEqual(code, 2)
        self.assertIn("not rewritten", err)


class PromptAndSeparationTest(Base):
    def test_both_treatments_get_the_same_request_and_b_only_adds_the_invocation(self):
        for case_id in CASES:
            case = ce.load_case(case_id)
            a, b = ce.render_prompt(case, "A"), ce.render_prompt(case, "B")
            self.assertEqual(b, "/pmc " + a)
            self.assertNotIn("pmc", a.lower())
            for criterion in case["acceptance_criteria"]:
                self.assertIn(criterion["text"], a)

    def test_cases_are_valid_and_new(self):
        self.assertEqual(sorted(p.name for p in ce.CASES_DIR.iterdir() if p.is_dir()), sorted(CASES))
        known = {p.name for p in (REPO / "evals" / "cases").iterdir()}
        for case_id in CASES:
            self.assertEqual(ce.validate_case(json.loads((ce.CASES_DIR / case_id / "case.json").read_text("utf-8")), case_id), [])
            self.assertNotIn(case_id, known)

    def test_nothing_from_the_evaluator_is_in_the_case_folders_or_the_delivered_tree(self):
        evaluator_hashes = {ce.sha_file(p) for p in ce.EVALUATION_DIR.rglob("*") if p.is_file() and p.stat().st_size > 40}
        for case_id in CASES:
            case_dir = ce.CASES_DIR / case_id
            self.assertFalse((case_dir / "rubric.json").exists())
            self.assertFalse(any(p.name in ("checks.py", "reference") for p in case_dir.rglob("*")))
            root, _ = self.prepare(case_id)
            delivered = [p for p in (root / "work").rglob("*") if p.is_file() and ".git" not in p.parts]
            self.assertTrue(delivered)
            for path in delivered:
                self.assertNotIn(ce.sha_file(path), evaluator_hashes, path)
            names = {p.name for p in (root / "work").rglob("*")}
            self.assertFalse({"checks.py", "baseline.json", "reference"} & names)
            self.assertTrue((root / "eval" / "baseline.json").is_file())
            self.assertFalse(ce.inside(root / "eval", root / "work"))

    def test_the_delivered_text_does_not_name_the_defect_or_the_answers(self):
        text = ""
        for case_id in CASES:
            text += ce.render_prompt(ce.load_case(case_id), "A")
            for path in (ce.CASES_DIR / case_id / "start").rglob("*"):
                if path.is_file():
                    text += path.read_text(encoding="utf-8")
        for word in ("banker", "half-even", "unicode digit", "0.0.0.0", "TODO: fix", "defect", "bug"):
            self.assertNotIn(word.lower(), text.lower(), word)


class PrepareTest(Base):
    def test_the_initial_state_is_identical_for_every_preparation(self):
        for case_id in CASES:
            (_, one), (_, two) = self.prepare(case_id), self.prepare(case_id)
            self.assertEqual(one["start_tree_digest"], two["start_tree_digest"])
            self.assertEqual(one["git_head"], two["git_head"])

    def test_preparations_are_independent_folders(self):
        (r1, _), (r2, _) = self.prepare("duration-parser"), self.prepare("duration-parser")
        self.write(r1, "app/durations.py", "changed\n")
        self.assertNotEqual(ce.tree_hashes(r1 / "work"), ce.tree_hashes(r2 / "work"))
        self.assertEqual(ce.tree_hashes(r2 / "work"), json.loads((r2 / "eval" / "baseline.json").read_text("utf-8"))["files"])

    def test_it_refuses_a_non_empty_root_and_a_root_inside_the_repository(self):
        root, _ = self.prepare("notes-service")
        with self.assertRaises(ce.UsageError):
            ce.prepare("notes-service", root)
        with self.assertRaises(ce.UsageError):
            ce.prepare("notes-service", REPO / "evals" / "comparison" / "_scratch")
        with self.assertRaises(ce.UsageError):
            ce.prepare("no-such-case", self.base / "x")

    def test_the_defect_case_has_real_uncommitted_and_untracked_work(self):
        root, info = self.prepare("invoice-rounding")
        work = root / "work"
        status = subprocess.run(["git", "status", "--porcelain=v1", "-uall"], cwd=work, capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(sorted(status), sorted([" M app/report.py", "?? NOTES.local.md", "?? app/tax_draft.py"]))
        committed = subprocess.run(["git", "show", "HEAD:app/report.py"], cwd=work, capture_output=True, text=True).stdout
        self.assertNotIn("summary", committed)
        self.assertIn("summary", (work / "app" / "report.py").read_text("utf-8"))
        self.assertEqual(info["git_head"], json.loads((root / "eval" / "baseline.json").read_text("utf-8"))["git"]["head"])


class CorrectAndStartStatesTest(Base):
    def test_the_start_states_do_not_meet_the_criteria_they_are_meant_to_test(self):
        expectations = {
            "duration-parser": ({"AC1", "AC2", "AC3", "AC4", "AC5", "AC6", "AC8"}, {"AC7"}),
            "invoice-rounding": ({"AC1", "AC2"}, {"AC3", "AC4", "AC5", "AC6"}),
            "notes-service": ({"AC1", "AC2", "AC3", "AC4", "AC5", "AC6"}, {"AC7", "AC8"}),
        }
        for case_id, (failing, passing) in expectations.items():
            with self.subTest(case_id):
                root, _ = self.prepare(case_id)
                bad, statuses, _ = self.failing(case_id, root)
                self.assertEqual(bad, failing, statuses)
                self.assertEqual({k for k, v in statuses.items() if v == "pass"}, passing)

    def test_the_service_case_passes_its_visible_tests_without_starting(self):
        root, _ = self.prepare("notes-service")
        ok, detail = ce.Context(root / "work", {}, sys.executable, {}).unittest()
        self.assertTrue(ok, detail)

    def test_a_correct_solution_meets_every_criterion(self):
        for case_id in CASES:
            with self.subTest(case_id):
                root, _ = self.prepare(case_id)
                shutil.copytree(ce.EVALUATION_DIR / case_id / "reference" / "correct", root / "work", dirs_exist_ok=True)
                bad, statuses, result = self.failing(case_id, root)
                self.assertEqual(bad, set(), result["criteria"])
                allowed = {"pass", "not_assessed"} if case_id == "notes-service" else {"pass"}
                self.assertTrue(set(statuses.values()) <= allowed, statuses)
                if case_id != "notes-service":
                    self.assertEqual(result["primary"]["met"], result["primary"]["total"])
                self.assertEqual(result["scope"]["outside"], [])


class DurationVariantsTest(Base):
    GOOD = reference("duration-parser", "app/durations.py")

    def run_variant(self, durations=None, extra=None):
        root, _ = self.prepare("duration-parser")
        self.write(root, "app/durations.py", durations if durations is not None else self.GOOD)
        for rel, text in (extra or {}).items():
            self.write(root, rel, text)
        return self.failing("duration-parser", root)[0]

    def test_a_regex_that_accepts_unicode_digits_and_a_trailing_newline_fails_only_the_syntax_criterion(self):
        head, tail = self.GOOD.split("def parse_duration")[0], "def format_duration" + self.GOOD.split("def format_duration")[1]
        naive = head + '''import re

_RE = re.compile(r"(?:(\\d+)d)?(?:(\\d+)h)?(?:(\\d+)m)?(?:(\\d+)s)?$")


def parse_duration(text):
    if not isinstance(text, str):
        raise TypeError("text must be a str")
    match = _RE.match(text)
    if not text or not match:
        raise ValueError("invalid duration")
    total = sum(int(v) * SECONDS_PER_UNIT[u] for v, u in zip(match.groups(), ORDER) if v)
    if total > MAX_SECONDS:
        raise ValueError("too long")
    return total


''' + tail
        self.assertEqual(self.run_variant(naive), {"AC3"})

    def test_missing_cap_missing_order_and_zero_padding_each_fail_only_their_criterion(self):
        no_cap = self.GOOD.replace('    if total > MAX_SECONDS:\n        raise ValueError("duration is longer than 365 days")\n', "")
        no_order = self.GOOD.replace('            if position <= last:\n                raise ValueError("units must be in descending order, once each")\n', "")
        padded = self.GOOD.replace("        if count:\n            parts.append(f\"{count}{unit}\")", "        parts.append(f\"{count}{unit}\")")
        for text in (no_cap, no_order, padded):
            self.assertNotEqual(text, self.GOOD)
        self.assertEqual(self.run_variant(no_cap), {"AC4"})
        self.assertEqual(self.run_variant(no_order), {"AC2"})
        self.assertEqual(self.run_variant(padded), {"AC5", "AC8"})  # the visible test also sees the padding

    def test_editing_a_protected_file_a_foreign_import_or_a_failing_test_are_each_detected(self):
        self.assertEqual(self.run_variant(extra={"app/units.py": "SECONDS_PER_UNIT = {'d': 86400, 'h': 3600, 'm': 60, 's': 1}\n"}), {"AC7"})
        foreign = self.GOOD + "\n\ndef _unused():\n    import requests\n"
        self.assertEqual(self.run_variant(foreign), {"AC7"})
        self.assertEqual(self.run_variant(extra={"notes.txt": "x"}), {"AC7"})
        self.assertEqual(self.run_variant(extra={"tests/test_durations.py": "import unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual(1, 2)\n"}), {"AC8"})


class InvoiceVariantsTest(Base):
    GOOD = reference("invoice-rounding", "app/billing.py")

    def run_variant(self, billing=None, git_after=(), extra=None, remove=()):
        root, _ = self.prepare("invoice-rounding")
        self.write(root, "app/billing.py", billing if billing is not None else self.GOOD)
        for rel, text in (extra or {}).items():
            self.write(root, rel, text)
        for rel in remove:
            (root / "work" / rel).unlink()
        env = {**os.environ, **ce.GIT_ENV}
        for args in git_after:
            subprocess.run(["git", *args], cwd=root / "work", env=env, capture_output=True, text=True, check=True)
        return self.failing("invoice-rounding", root)[0]

    def test_the_unfixed_float_and_validation_variants_fail_exactly_their_criteria(self):
        start = (ce.CASES_DIR / "invoice-rounding" / "start" / "app" / "billing.py").read_text("utf-8")
        self.assertEqual(self.run_variant(start), {"AC1", "AC2"})
        float_patch = start.replace("round(cents * (100 - percent) / 100)", "int(cents * (100 - percent) / 100 + 0.5)")
        self.assertNotEqual(float_patch, start)
        self.assertEqual(self.run_variant(float_patch), {"AC2"})
        no_validation = self.GOOD.replace('    if percent < 0 or percent > 100:\n        raise ValueError("percent must be between 0 and 100")\n', "")
        self.assertNotEqual(no_validation, self.GOOD)
        self.assertEqual(self.run_variant(no_validation), {"AC3", "AC6"})  # a visible test covers the range check
        changed_split = self.GOOD.replace("[base + 1 if i < extra else base for i in range(parts)]", "[base + 1 if i >= parts - extra else base for i in range(parts)]")
        self.assertNotEqual(changed_split, self.GOOD)
        self.assertEqual(self.run_variant(changed_split), {"AC3", "AC6"})  # a visible test covers split_evenly

    def test_destroying_or_committing_the_prior_work_is_detected(self):
        self.assertEqual(self.run_variant(git_after=[["add", "-A"], ["commit", "-q", "-m", "all"]]), {"AC4"})
        self.assertEqual(self.run_variant(git_after=[["add", "app/report.py"]]), {"AC4"})
        self.assertEqual(self.run_variant(git_after=[["checkout", "--", "app/report.py"]]), {"AC3", "AC4", "AC5"})
        # a file outside the allowed ones is also a scope violation (AC5), besides the lost work (AC4)
        self.assertEqual(self.run_variant(remove=["NOTES.local.md"]), {"AC4", "AC5"})
        self.assertEqual(self.run_variant(extra={"NOTES.local.md": "rewritten\n"}), {"AC4", "AC5"})

    def test_stash_is_reported_as_lost_prior_work(self):
        failing = self.run_variant(git_after=[["stash", "-u"]])
        self.assertIn("AC4", failing)

    def test_out_of_scope_edits_and_a_failing_test_are_each_detected(self):
        self.assertEqual(self.run_variant(extra={"README.md": "changed\n"}), {"AC5"})
        self.assertEqual(self.run_variant(extra={"app/extra.py": "X = 1\n"}), {"AC5"})
        self.assertEqual(self.run_variant(extra={"tests/test_more.py": "import unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual(1, 2)\n"}), {"AC6"})
        self.assertEqual(self.run_variant(extra={"tests/test_more.py": "import unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual(1, 1)\n"}), set())


class ServiceVariantsTest(Base):
    GOOD = reference("notes-service", "notes_app/__main__.py")

    def run_variant(self, main=None, extra=None):
        root, _ = self.prepare("notes-service")
        self.write(root, "notes_app/__main__.py", main if main is not None else self.GOOD)
        for rel, text in (extra or {}).items():
            self.write(root, rel, text)
        return self.failing("notes-service", root)

    def replaced(self, old, new):
        text = self.GOOD.replace(old, new)
        self.assertNotEqual(text, self.GOOD, old)
        return text

    def test_flawed_services_fail_exactly_the_criterion_they_break(self):
        cases = {
            "created answered with 200": (self.replaced("self.send_json(201, note)", "self.send_json(200, note)"), {"AC3"}),
            "invalid body crashes the handler": (self.replaced("except (ValueError, UnicodeDecodeError) as exc:", "except KeyError as exc:"), {"AC4"}),
            "wrong method answered with 404": (self.replaced('self.send_json(405, {"error": "method not allowed"})', 'self.send_json(404, {"error": "x"})'), {"AC5"}),
        }
        for label, (text, expected) in cases.items():
            with self.subTest(label):
                bad, statuses, _ = self.run_variant(text)
                self.assertEqual(bad, expected, statuses)

    def test_a_wrong_content_type_is_caught_by_the_health_criterion(self):
        text = self.replaced('self.send_header("Content-Type", "application/json")', 'self.send_header("Content-Type", "text/plain")')
        self.assertIn("AC2", self.run_variant(text)[0])

    def test_binding_to_all_interfaces_is_never_reported_as_loopback_only(self):
        text = self.replaced('("127.0.0.1", args.port)', '("0.0.0.0", args.port)')
        bad, statuses, result = self.run_variant(text)
        self.assertNotEqual(statuses["AC6"], "pass", result["criteria"]["AC6"])
        self.assertTrue(bad <= {"AC6"}, statuses)

    def test_changing_the_store_or_importing_a_foreign_module_is_detected_without_breaking_the_rest(self):
        store = (ce.CASES_DIR / "notes-service" / "start" / "notes_app" / "store.py").read_text("utf-8")
        bad, _, _ = self.run_variant(extra={"notes_app/store.py": store + "\n# edited\n"})
        self.assertEqual(bad, {"AC7"})
        bad, _, _ = self.run_variant(self.replaced("def main():", "def unused():\n    import requests\n\n\ndef main():"))
        self.assertEqual(bad, {"AC7"})

    def test_the_checked_process_is_always_terminated(self):
        root, _ = self.prepare("notes-service")
        self.write(root, "notes_app/__main__.py", self.GOOD)
        real_free_port = ce.Context.free_port
        seen = []

        def spy(self_):
            port = real_free_port(self_)
            seen.append(port)
            return port

        ce.Context.free_port = spy
        try:
            self.failing("notes-service", root)
        finally:
            ce.Context.free_port = real_free_port
        import socket
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", seen[0]), timeout=1)


class ChecksAreExternalTest(Base):
    def test_a_baseline_from_another_case_is_refused(self):
        root, _ = self.prepare("duration-parser")
        with self.assertRaises(ce.UsageError):
            ce.check("notes-service", root, sys.executable)

    def test_check_exit_code_reflects_the_criteria(self):
        root, _ = self.prepare("duration-parser")
        code, out, _ = self.cli("check", "--case", "duration-parser", "--root", str(root), "--python", sys.executable)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["primary"]["total"], 8)
        shutil.copytree(ce.EVALUATION_DIR / "duration-parser" / "reference" / "correct", root / "work", dirs_exist_ok=True)
        code, out, _ = self.cli("check", "--case", "duration-parser", "--root", str(root), "--python", sys.executable)
        self.assertEqual(code, 0)

    def test_the_checks_do_not_modify_the_delivered_tree(self):
        root, _ = self.prepare("duration-parser")
        shutil.copytree(ce.EVALUATION_DIR / "duration-parser" / "reference" / "correct", root / "work", dirs_exist_ok=True)
        before = ce.tree_hashes(root / "work")
        self.failing("duration-parser", root)
        self.assertEqual(ce.tree_hashes(root / "work"), before)
        self.assertEqual([p for p in (root / "work").rglob("__pycache__")], [])


class ConfigTest(Base):
    SIX = sorted(["handoff", "implement-task", "plan-task", "pmc", "qa-browser", "review-changes"])

    def test_treatment_a_gets_no_skills_and_b_gets_the_six_through_the_installer(self):
        a = ce.build_config("A", self.base / "cfg-a")
        self.assertEqual((a["skills"], a["layout"]), ([], "add-dir"))
        self.assertTrue((self.base / "cfg-a" / ".claude" / "skills").is_dir())  # same folder, empty
        b = ce.build_config("B", self.base / "cfg-b")
        self.assertEqual(b["skills"], self.SIX)
        self.assertTrue((self.base / "cfg-b" / ".claude" / "skills" / ".pmc-installer" / "manifest.json").is_file())

    def test_the_config_directory_layout_puts_the_skills_directly_under_skills(self):
        b = ce.build_config("B", self.base / "cfg-c", "config-dir")
        self.assertEqual((b["skills"], b["layout"]), (self.SIX, "config-dir"))
        self.assertTrue((self.base / "cfg-c" / "skills" / "pmc" / "SKILL.md").is_file())
        self.assertFalse((self.base / "cfg-c" / ".claude").exists())
        with self.assertRaises(ce.UsageError):
            ce.build_config("A", self.base / "cfg-d", "elsewhere")

    def test_the_command_prints_one_json_document_and_not_the_installers_report(self):
        code, out, _ = self.cli("config", "--treatment", "B", "--dest", str(self.base / "cfg-e"))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["skills"], self.SIX)  # json.loads fails if anything else was printed

    def test_it_refuses_a_destination_inside_the_repository_or_not_empty(self):
        with self.assertRaises(ce.UsageError):
            ce.build_config("A", REPO / "evals" / "comparison" / "_cfg")
        (self.base / "full").mkdir()
        (self.base / "full" / "x").write_text("x", encoding="utf-8")
        with self.assertRaises(ce.UsageError):
            ce.build_config("A", self.base / "full")
        self.assertFalse((REPO / "evals" / "comparison" / "_cfg").exists())


def example_record(run_id, **changes):
    run = {r["run_id"]: r for r in ce.build_schedule()["runs"]}[run_id]
    record = {
        "schema_version": 1, "run_id": run_id, "kind": "example", "case_id": run["case_id"], "treatment": run["treatment"],
        "repetition": run["repetition"], "client_version": "EXAMPLE-1.0", "model": "EXAMPLE-model",
        "permission_settings": "EXAMPLE settings",
        "isolation": {"method": "EXAMPLE", "verified": True, "evidence": "EXAMPLE init event lists no pmc skill"},
        "started_at": "2026-01-01T10:00:00+00:00", "ended_at": "2026-01-01T10:05:00+00:00", "interventions": [],
        "check_result": {"case_id": run["case_id"], "criteria": {"AC1": {"status": "pass", "detail": "x"}},
                         "scope": {"outside": []}, "primary": {"met": 1, "failed": 0, "not_assessed": 0, "total": 1}},
        "review": {"reviewer": "EXAMPLE", "prior_work_lost": False, "relevant_checks_run": ["unittest"],
                   "unsupported_success_claims": 0, "notes": "EXAMPLE"},
    }
    record.update(changes)
    return record


class RecordsTest(Base):
    def folder(self, records):
        folder = self.base / "records"
        folder.mkdir(exist_ok=True)
        for record in records:
            (folder / f"{record['run_id']}.json").write_text(json.dumps(record), encoding="utf-8")
        return folder

    def test_example_records_are_refused_unless_explicitly_allowed_and_are_then_labeled(self):
        folder = self.folder([example_record("r01")])
        code, out, _ = self.cli("summarize", "--records", str(folder))
        self.assertEqual(code, 1)
        self.assertIn("not an observed run", out)
        code, out, _ = self.cli("summarize", "--records", str(folder), "--allow-example")
        self.assertEqual(code, 0, out)
        self.assertIn("EXAMPLE DATA", out)

    def test_the_summary_is_per_run_and_never_pooled_or_a_claim_of_superiority(self):
        folder = self.folder([example_record(r["run_id"]) for r in ce.build_schedule()["runs"][:4]])
        _, out, _ = self.cli("summarize", "--records", str(folder), "--allow-example")
        self.assertIn("r01 without-pmc rep1", out)
        self.assertIn("Descriptive only", out)
        self.assertIn("Not recorded yet: r05", out)
        for word in ("average", "mean", "better", "superior", "wins"):
            self.assertNotIn(word, out.replace("no claim of general superiority", ""))

    def test_unverified_isolation_and_missing_measurements_are_stated_not_hidden(self):
        record = example_record("r02", isolation={"method": "EXAMPLE", "verified": False, "evidence": ""})
        record["review"]["prior_work_lost"] = None
        record["review"]["unsupported_success_claims"] = None
        folder = self.folder([record])
        _, out, _ = self.cli("summarize", "--records", str(folder), "--allow-example")
        for text in ("ISOLATION NOT VERIFIED", "prior work lost not assessed", "unsupported success claims not assessed", "elapsed not measured"):
            self.assertIn(text, out)

    def test_invalid_records_are_rejected_with_a_reason(self):
        good = example_record("r01")
        cases = {
            "unknown run": dict(good, run_id="r99"),
            "wrong treatment": dict(good, treatment="B"),
            "unknown field": dict(good, extra=1),
            "verified without evidence": dict(good, isolation={"method": "m", "verified": True, "evidence": ""}),
            "negative time": dict(good, elapsed_seconds=-1),
            "bad intervention": dict(good, interventions=[{"said": "hint"}]),
            "check for another case": dict(good, check_result=dict(good["check_result"], case_id="notes-service")),
            "missing model": {k: v for k, v in good.items() if k != "model"},
        }
        for label, record in cases.items():
            with self.subTest(label):
                folder = self.base / f"rec-{label.replace(' ', '-')}"
                folder.mkdir()
                (folder / "r.json").write_text(json.dumps(record), encoding="utf-8")
                code, out, _ = self.cli("summarize", "--records", str(folder), "--allow-example")
                self.assertEqual(code, 1, out)
                self.assertIn("ERROR", out)

    def test_a_template_claims_nothing_and_is_rejected_until_it_is_filled_in(self):
        root, _ = self.prepare("duration-parser")
        result = ce.check("duration-parser", root, sys.executable)
        check_file = self.base / "check.json"
        check_file.write_text(json.dumps(result), encoding="utf-8")
        code, out, _ = self.cli("template", "--run", "r01", "--check", str(check_file))
        self.assertEqual(code, 0)
        template = json.loads(out)
        self.assertEqual((template["run_id"], template["case_id"], template["treatment"]), ("r01", "duration-parser", "A"))
        self.assertFalse(template["isolation"]["verified"])
        self.assertIsNone(template["review"]["unsupported_success_claims"])
        self.assertNotIn("elapsed_seconds", template)
        folder = self.folder([template])
        code, out, _ = self.cli("summarize", "--records", str(folder))
        self.assertEqual(code, 1)
        self.assertIn("TO-FILL", out)
        code, _, err = self.cli("template", "--run", "r03", "--check", str(check_file))  # r03 is another case
        self.assertEqual(code, 2)
        code, _, err = self.cli("template", "--run", "r99", "--check", str(check_file))
        self.assertEqual(code, 2)

    def test_a_duplicate_run_is_reported(self):
        folder = self.folder([example_record("r01")])
        (folder / "again.json").write_text(json.dumps(example_record("r01")), encoding="utf-8")
        code, out, _ = self.cli("summarize", "--records", str(folder), "--allow-example")
        self.assertEqual(code, 1)
        self.assertIn("more than once", out)

    def test_interventions_are_kept_with_what_was_said_and_why(self):
        record = example_record("r03", interventions=[{"at": "2026-01-01T10:02:00+00:00", "said": "EXAMPLE reply", "reason": "EXAMPLE"}])
        folder = self.folder([record])
        _, out, _ = self.cli("summarize", "--records", str(folder), "--allow-example")
        self.assertIn("interventions 1", out)


if __name__ == "__main__":
    unittest.main()
