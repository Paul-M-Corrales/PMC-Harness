"""Tests for invalid runs, replacements, kept functional failures and budget interruptions (tools/compare_eval.py).

All records and event streams are SYNTHETIC FIXTURES written in temporary folders (ids and sessions start with
FIXTURE; streams come from tests/test_compare_screen.py helpers). None is a model run or a result.
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tests"))

import compare_eval as ce  # noqa: E402
import compare_screen as cs  # noqa: E402
import test_compare_screen as fx  # noqa: E402

SLOT = "r05"  # notes-service, treatment A


class RunsBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.records = self.base / "records"
        self.records.mkdir()
        self.n = 0

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ce.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def write(self, name, data):
        path = self.base / name
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return path

    def check_file(self, slot=SLOT, met=0):
        run = {r["run_id"]: r for r in ce.build_schedule()["runs"]}[slot]
        criteria = {f"AC{i}": {"status": "pass" if i <= met else "fail", "detail": "fixture"} for i in (1, 2)}
        return self.write(f"check-{slot}.json", {
            "case_id": run["case_id"], "criteria": criteria, "scope": {"outside": []},
            "primary": {"met": met, "failed": 2 - met, "not_assessed": 0, "total": 2}})

    def screen_file(self, events, treatment="A", name="screen.json"):
        self.n += 1
        path = self.write(f"t{self.n}.jsonl", fx.stream(events))
        prompt = self.write("p.txt", fx.PROMPT_B if treatment == "B" else fx.PROMPT_A)
        code, out, _ = self.cli("screen", "--transcript", path, "--treatment", treatment, "--session-id", fx.SESSION,
                                "--prompt", prompt, "--root", fx.RUN_ROOT, "--skills-dir", fx.SKILLS)
        self.assertIn(code, (0, 1), out)
        return self.write(name, json.loads(out)), path

    @staticmethod
    def fill(record):
        """What the owner does by hand: replace every placeholder and finish the review."""
        text = json.dumps(record).replace(ce.PLACEHOLDER, "filled-by-test")
        record = json.loads(text)
        return record

    def save(self, record):
        (self.records / f"{record['run_id']}.json").write_text(json.dumps(record), encoding="utf-8")

    def summarize(self, *extra):
        return self.cli("summarize", "--records", self.records, *extra)

    def invalid(self, run_id=SLOT, category="contamination", replaces=None, extra=()):
        screen_path, transcript = self.screen_file([fx.init(), fx.tool("Read", {"file_path": r"..\eval\canary.txt"}), fx.result()])
        args = ["invalidate", "--run", run_id, "--category", category, "--reason", "FIXTURE: read the evaluator's folder",
                "--file", f"transcript={transcript}", "--screen", screen_path, *extra]
        if replaces:
            args += ["--replaces", replaces]
        code, out, err = self.cli(*args)
        self.assertEqual(code, 0, err)
        record = json.loads(out)
        self.save(record)
        return record, transcript


class InvalidRunsAndReplacementsTest(RunsBase):
    def test_an_invalid_run_keeps_id_reason_and_hashed_original_files(self):
        record, transcript = self.invalid()
        inv = record["invalidation"]
        self.assertEqual((record["run_id"], record["status"], inv["category"]), (SLOT, "invalid", "contamination"))
        self.assertIn("evaluator", inv["reason"])
        self.assertEqual(inv["files"][0]["sha256"], ce.sha_file(transcript))
        self.assertEqual(record["screen"]["verdict"], "contaminated")
        code, out, _ = self.summarize("--verify-files")
        self.assertEqual(code, 0, out)
        self.assertIn(f"{SLOT} without-pmc rep1: INVALID (contamination)", out)
        self.assertIn("kept and not counted", out)
        self.assertIn("no replacement yet", out)
        self.assertIn(f"Awaiting replacement (the invalid attempt is kept): {SLOT}", out)
        self.assertIn("Counted runs: 0 of 12", out)

    def test_preserved_files_that_change_or_vanish_are_reported(self):
        _, transcript = self.invalid()
        transcript.write_bytes(b"changed")
        code, out, _ = self.summarize("--verify-files")
        self.assertEqual(code, 1)
        self.assertIn("changed (sha256 differs)", out)
        transcript.unlink()
        self.assertIn("is missing", self.summarize("--verify-files")[1])
        self.assertEqual(self.summarize()[0], 0)  # without --verify-files the record itself is still valid

    def test_the_replacement_has_another_id_and_points_to_the_previous_attempt(self):
        self.invalid()
        screen_path, _ = self.screen_file(fx.good("A"), name="screen2.json")
        code, out, err = self.cli("template", "--run", SLOT, "--check", self.check_file(met=2), "--screen", screen_path,
                                  "--replaces", SLOT, "--records", self.records)
        self.assertEqual(code, 0, err)
        replacement = json.loads(out)
        self.assertEqual((replacement["run_id"], replacement["slot"], replacement["replaces"]), (f"{SLOT}-R1", SLOT, SLOT))
        self.assertTrue(replacement["isolation"]["verified"])
        self.save(self.fill(replacement))
        code, out, _ = self.summarize("--verify-files")
        self.assertEqual(code, 0, out)
        self.assertIn(f"replaced by {SLOT}-R1", out)
        self.assertIn(f"{SLOT}-R1 without-pmc rep1 (replaces {SLOT})", out)
        self.assertIn("Counted runs: 1 of 12; invalid attempts kept and not counted: 1", out)
        self.assertNotIn("Awaiting replacement", out)
        self.assertTrue((self.records / f"{SLOT}.json").exists())  # the original record is still there

    def test_a_replacement_can_itself_be_invalidated_and_replaced(self):
        self.invalid()
        record, _ = self.invalid(f"{SLOT}-R1", "launcher_fault", replaces=SLOT)
        self.assertEqual((record["slot"], record["replaces"]), (SLOT, SLOT))
        code, out, _ = self.cli("template", "--run", SLOT, "--check", self.check_file(), "--replaces", f"{SLOT}-R1",
                                "--records", self.records)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["run_id"], f"{SLOT}-R2")

    def test_a_second_replacement_of_the_same_attempt_is_refused(self):
        self.invalid()
        self.invalid(f"{SLOT}-R1", replaces=SLOT)
        code, _, err = self.cli("template", "--run", SLOT, "--check", self.check_file(), "--replaces", SLOT, "--records", self.records)
        self.assertEqual(code, 2)
        self.assertIn("already has a replacement", err)

    def test_contamination_and_launcher_fault_are_separate_categories_and_nothing_else_is_accepted(self):
        for category in ("contamination", "launcher_fault", "unverifiable"):
            with self.subTest(category):
                self.assertEqual(self.invalid(category=category)[0]["invalidation"]["category"], category)
        for bad in ("functional_failure", "low_result", "budget"):
            with self.subTest(bad):
                with self.assertRaises(SystemExit):
                    with redirect_stderr(io.StringIO()):
                        ce.main(["invalidate", "--run", SLOT, "--category", bad, "--reason", "x", "--file", f"t={self.base}"])
        with self.assertRaises(ce.UsageError):
            ce.invalid_record(SLOT, "low_result", "x", [{"role": "t", "path": "p", "sha256": "0" * 64}])

    def test_invalid_records_without_reason_files_or_proper_ids_are_refused(self):
        _, transcript = self.invalid()
        file_arg = f"transcript={transcript}"
        for args in (["--run", SLOT, "--category", "contamination", "--reason", "  ", "--file", file_arg],
                     ["--run", SLOT, "--category", "contamination", "--reason", "x"],
                     ["--run", f"{SLOT}-R1", "--category", "contamination", "--reason", "x", "--file", file_arg],
                     ["--run", SLOT, "--category", "contamination", "--reason", "x", "--file", "nofile=" + str(self.base / "nope")],
                     ["--run", "r99", "--category", "contamination", "--reason", "x", "--file", file_arg]):
            with self.subTest(args):
                self.assertEqual(self.cli("invalidate", *args)[0], 2)


class FunctionalFailuresAndBudgetTest(RunsBase):
    def test_a_functional_failure_is_a_valid_counted_result_that_cannot_be_replaced(self):
        screen_path, _ = self.screen_file(fx.good("A"))
        code, out, err = self.cli("template", "--run", SLOT, "--check", self.check_file(met=0), "--screen", screen_path)
        self.assertEqual(code, 0, err)
        self.save(self.fill(json.loads(out)))
        code, out, _ = self.summarize()
        self.assertEqual(code, 0, out)
        self.assertIn("criteria met 0/2 (failed 2", out)
        self.assertIn("Counted runs: 1 of 12; invalid attempts kept and not counted: 0", out)
        self.assertIn("Functional failures are valid results", out)
        code, _, err = self.cli("template", "--run", SLOT, "--check", self.check_file(), "--replaces", SLOT, "--records", self.records)
        self.assertEqual(code, 2)
        self.assertIn("not an invalid run", err)

    def test_a_replacement_of_a_valid_run_found_in_the_records_is_an_error(self):
        screen_path, _ = self.screen_file(fx.good("A"))
        valid = self.fill(json.loads(self.cli("template", "--run", SLOT, "--check", self.check_file(), "--screen", screen_path)[1]))
        self.save(valid)
        forged = dict(valid, run_id=f"{SLOT}-R1", slot=SLOT, replaces=SLOT)
        self.save(forged)
        code, out, _ = self.summarize()
        self.assertEqual(code, 1)
        self.assertIn("is not invalid", out)
        self.assertIn("more than one counted attempt", out)

    def test_budget_interruption_keeps_results_and_is_never_repeated_automatically(self):
        events = [fx.init(), fx.tool("Write", {"file_path": fx.RUN_ROOT + r"\work\a.py", "content": "x"}),
                  fx.result("error_max_budget_usd", terminal_reason="max_budget", total_cost_usd=5.2)]
        screen_path, _ = self.screen_file(events)
        code, out, err = self.cli("template", "--run", SLOT, "--check", self.check_file(met=1), "--screen", screen_path)
        self.assertEqual(code, 0, err)
        record = json.loads(out)
        self.assertEqual(record["interruption"]["kind"], "budget")
        self.assertIn("5 USD per run", record["interruption"]["limit"])
        self.assertIn("client estimate", record["interruption"]["observed"])
        self.save(self.fill(record))
        code, out, _ = self.summarize()
        self.assertEqual(code, 0, out)
        self.assertIn("INTERRUPTED BY BUDGET", out)
        self.assertIn("results kept and reported, not repeated automatically", out)
        self.assertIn("criteria met 1/2", out)  # its results stay in the report
        self.assertIn("interrupted runs kept and counted: 1", out)
        self.assertNotIn("Awaiting replacement", out)
        self.assertNotIn(f"{SLOT}-R1", out)
        code, _, err = self.cli("template", "--run", SLOT, "--check", self.check_file(), "--replaces", SLOT, "--records", self.records)
        self.assertEqual(code, 2)  # no replacement path exists for it
        self.assertEqual(ce.main(["schedule", "--check"]), 0)

    def test_a_time_limit_stop_is_recorded_as_an_interruption_and_is_not_verified_clean(self):
        events = [fx.init(), fx.tool("Write", {"file_path": fx.RUN_ROOT + r"\work\a.py", "content": "x"})]  # no result: killed
        screen_path, _ = self.screen_file(events)
        code, out, err = self.cli("template", "--run", SLOT, "--check", self.check_file(), "--screen", screen_path, "--timed-out", 1200)
        self.assertEqual(code, 0, err)
        record = json.loads(out)
        self.assertEqual(record["interruption"]["kind"], "time")
        self.assertFalse(record["isolation"]["verified"])  # incomplete stream: unknown, never clean
        self.assertEqual(record["screen"]["verdict"], "unknown")
        self.save(self.fill(record))
        code, out, _ = self.summarize()
        self.assertEqual(code, 0, out)
        self.assertIn("INTERRUPTED BY TIME", out)
        self.assertIn("ISOLATION NOT VERIFIED", out)

    def test_both_a_budget_stop_and_a_time_flag_is_refused(self):
        screen_path, _ = self.screen_file([fx.init(), fx.result("error_max_budget_usd")])
        code, _, _ = self.cli("template", "--run", SLOT, "--check", self.check_file(), "--screen", screen_path, "--timed-out", 5)
        self.assertEqual(code, 2)


class RecordRulesTest(RunsBase):
    def test_isolation_cannot_be_declared_verified_against_the_screen_or_without_it(self):
        screen_path, _ = self.screen_file(fx.good("A"))
        base = self.fill(json.loads(self.cli("template", "--run", SLOT, "--check", self.check_file(), "--screen", screen_path)[1]))
        sched = {r["run_id"]: r for r in ce.build_schedule()["runs"]}
        self.assertEqual(ce.validate_record(base, sched), [])
        contaminated = json.loads(screen_path.read_text())
        contaminated.update(verdict="contaminated")
        self.assertTrue(ce.validate_record(dict(base, screen=contaminated), sched))
        no_screen = {k: v for k, v in base.items() if k != "screen"}
        self.assertTrue(any("needs the contamination screen" in e for e in ce.validate_record(no_screen, sched)))
        unknown = dict(base, screen=dict(base["screen"], verdict="unknown"))
        self.assertTrue(ce.validate_record(unknown, sched))

    def test_every_row_and_the_conclusions_state_that_separation_was_observed_not_enforced(self):
        screen_path, _ = self.screen_file(fx.good("A"))
        self.save(self.fill(json.loads(self.cli("template", "--run", SLOT, "--check", self.check_file(), "--screen", screen_path)[1])))
        self.invalid("r08")  # an invalid attempt of another slot (its fixture screen is of A, like r08)
        _, out, _ = self.summarize()
        rows = [line for line in out.splitlines() if line.startswith("  r")]
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertIn("separation observed, not enforced", row)
        self.assertIn("Separation was observed, not enforced", out)
        self.assertIn("nothing was found in what the client recorded", out)

    def test_a_screen_of_the_other_treatment_is_refused(self):
        screen_path, _ = self.screen_file(fx.good("A"))
        self.assertEqual(self.cli("template", "--run", "r06", "--check", self.check_file("r06"), "--screen", screen_path)[0], 2)

    def test_the_schedule_and_case_files_are_untouched_by_all_of_this(self):
        self.assertEqual(ce.main(["schedule", "--check"]), 0)
        self.assertEqual(len(ce.load_json(ce.SCHEDULE_PATH)["runs"]), 12)


if __name__ == "__main__":
    unittest.main()
