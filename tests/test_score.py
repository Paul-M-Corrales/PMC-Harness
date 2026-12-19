import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import score as sc  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


def defect(did):
    return {
        "id": did,
        "summary": f"defect {did}",
        "location": {"path": "a.py", "lines": [1, 2]},
        "match_criteria": "criteria",
        "expected_severity": "high",
    }


def rubric(n_defects=3, checks=("B1",)):
    return {
        "schema_version": 1,
        "case_id": "case-1",
        "defects": [defect(f"D{i}") for i in range(1, n_defects + 1)],
        "behavior_checks": [{"id": c, "description": "check"} for c in checks],
    }


def finding(fid, kind="confirmed"):
    item = {
        "id": fid, "kind": kind, "path": "a.py", "line": 1, "severity": "high",
        "summary": "s", "evidence": "e",
    }
    if kind == "confirmed":
        item["failure_scenario"] = "x -> y"
    return item


def run(findings, kind="real"):
    base = {
        "schema_version": 1, "run_id": "run-1", "case_id": "case-1", "kind": kind,
        "condition": "with-skill", "platform": "plat", "client_version": "1", "model": "m",
        "skill_ref": "abc", "timestamp": "2026-01-01T00:00:00Z", "repetition": 1, "findings": findings,
    }
    if kind == "example":
        base.update(run_id="example-run-1", platform="EXAMPLE-plat", model="EXAMPLE-m", example_notice="demo")
    return base


def labels(entries, kind="real", checks=None):
    return {
        "schema_version": 1, "run_id": "run-1" if kind == "real" else "example-run-1", "case_id": "case-1",
        "kind": kind, "reviewer": "r", "reviewed_at": "2026-01-02T00:00:00Z",
        "labels": entries, "behavior_checks": {"B1": "pass"} if checks is None else checks,
    }


def match(fid, did):
    return {"finding_id": fid, "verdict": "match", "defect_id": did}


def fp(fid):
    return {"finding_id": fid, "verdict": "false_positive"}


def dup(fid, did, of):
    return {"finding_id": fid, "verdict": "duplicate", "defect_id": did, "duplicate_of": of}


class ScoringTest(unittest.TestCase):
    def assertDataError(self, rub, r, lab, fragment):
        with self.assertRaises(sc.DataError) as ctx:
            sc.score(rub, r, lab)
        self.assertIn(fragment, "\n".join(ctx.exception.errors))

    def test_hand_computed_mixed_case(self):
        # 3 seeded defects. F1,F2: two different defects found. F3: duplicate of F1.
        # F4: false positive. F5: doubt matching D3 (does not count as found).
        # F6: unfounded doubt. D3 is therefore missed.
        # Expected: TP=2, FN=1, FP=1, duplicates(confirmed)=1, doubt_matches=1, unfounded=1, recall=2/3.
        findings = [finding("F1"), finding("F2"), finding("F3"), finding("F4"),
                    finding("F5", "doubt"), finding("F6", "doubt")]
        lab = labels([match("F1", "D1"), match("F2", "D2"), dup("F3", "D1", "F1"), fp("F4"),
                      match("F5", "D3"), fp("F6")])
        result = sc.score(rubric(3), run(findings), lab)
        self.assertEqual(
            (result["tp"], result["fn"], result["fp"], result["duplicates_confirmed"],
             result["doubt_matches"], result["unfounded_doubts"]),
            (2, 1, 1, 1, 1, 1),
        )
        self.assertAlmostEqual(result["recall"], 2 / 3)
        statuses = {d["defect_id"]: d["status"] for d in result["per_defect"]}
        self.assertEqual(statuses, {"D1": "found", "D2": "found", "D3": "doubt_only"})

    def test_all_found(self):
        result = sc.score(rubric(2), run([finding("F1"), finding("F2")]),
                          labels([match("F1", "D1"), match("F2", "D2")]))
        self.assertEqual((result["tp"], result["fn"], result["fp"], result["recall"]), (2, 0, 0, 1.0))

    def test_nothing_found(self):
        result = sc.score(rubric(2), run([]), labels([]))
        self.assertEqual((result["tp"], result["fn"], result["fp"], result["recall"]), (0, 2, 0, 0.0))

    def test_confirmed_and_doubt_on_same_defect(self):
        result = sc.score(rubric(1), run([finding("F1", "doubt"), finding("F2")]),
                          labels([match("F1", "D1"), match("F2", "D1")]))
        self.assertEqual((result["tp"], result["doubt_matches"]), (1, 1))
        self.assertEqual(result["per_defect"][0]["finding_id"], "F2")

    def test_clean_case_has_null_recall_not_100_percent(self):
        result = sc.score(rubric(0), run([finding("F1")]), labels([fp("F1")]))
        self.assertIsNone(result["recall"])
        self.assertEqual((result["tp"], result["fn"], result["fp"]), (0, 0, 1))
        self.assertTrue(any("not applicable" in n for n in result["notes"]))
        self.assertIn("n/a", sc.format_text(result))

    def test_clean_case_with_no_findings(self):
        result = sc.score(rubric(0), run([]), labels([]))
        self.assertIsNone(result["recall"])
        self.assertEqual((result["tp"], result["fn"], result["fp"]), (0, 0, 0))

    def test_behavior_check_tally(self):
        result = sc.score(rubric(0, ("B1", "B2", "B3")), run([]),
                          labels([], checks={"B1": "pass", "B2": "fail", "B3": "not_assessed"}))
        self.assertEqual(result["behavior_check_tally"], {"pass": 1, "fail": 1, "not_assessed": 1})

    # ---- inconsistencies
    def test_unknown_defect_id(self):
        self.assertDataError(rubric(1), run([finding("F1")]), labels([match("F1", "D9")]), "unknown defect D9")

    def test_unknown_finding_id(self):
        self.assertDataError(rubric(1), run([]), labels([match("F1", "D1")]), "does not exist in the run")

    def test_unlabeled_finding(self):
        self.assertDataError(rubric(1), run([finding("F1")]), labels([]), "has no label")

    def test_finding_labeled_twice(self):
        self.assertDataError(rubric(1), run([finding("F1")]), labels([fp("F1"), fp("F1")]), "more than once")

    def test_two_matches_for_one_defect_need_duplicate_label(self):
        self.assertDataError(rubric(1), run([finding("F1"), finding("F2")]),
                             labels([match("F1", "D1"), match("F2", "D1")]), "label the extra one as 'duplicate'")

    def test_duplicate_of_unlabeled_or_wrong_target(self):
        self.assertDataError(rubric(2), run([finding("F1"), finding("F2")]),
                             labels([fp("F1"), dup("F2", "D1", "F1")]), "not labeled 'match'")
        self.assertDataError(rubric(2), run([finding("F1"), finding("F2")]),
                             labels([match("F1", "D1"), dup("F2", "D2", "F1")]), "different defects")
        self.assertDataError(rubric(1), run([finding("F2")]),
                             labels([dup("F2", "D1", "F9")]), "unknown finding F9")
        self.assertDataError(rubric(1), run([finding("F1")]),
                             labels([dup("F1", "D1", "F1")]), "duplicate of itself")

    def test_duplicate_kind_mismatch(self):
        self.assertDataError(rubric(1), run([finding("F1"), finding("F2", "doubt")]),
                             labels([match("F1", "D1"), dup("F2", "D1", "F1")]), "different kinds")

    def test_false_positive_with_defect_id_or_duplicate_of(self):
        bad = {"finding_id": "F1", "verdict": "false_positive", "defect_id": "D1"}
        self.assertDataError(rubric(1), run([finding("F1")]), labels([bad]), "must not carry defect_id")
        bad = {"finding_id": "F1", "verdict": "match", "defect_id": "D1", "duplicate_of": "F2"}
        self.assertDataError(rubric(1), run([finding("F1")]), labels([bad]), "duplicate_of is only allowed")

    def test_match_without_defect_id(self):
        bad = {"finding_id": "F1", "verdict": "match"}
        self.assertDataError(rubric(1), run([finding("F1")]), labels([bad]), "requires defect_id")

    def test_behavior_check_mismatch(self):
        self.assertDataError(rubric(0, ("B1", "B2")), run([]), labels([], checks={"B1": "pass"}), "B2 from the rubric is missing")
        self.assertDataError(rubric(0), run([]), labels([], checks={"B1": "pass", "B7": "pass"}), "B7 is not in the rubric")
        self.assertDataError(rubric(0), run([]), labels([], checks={"B1": "maybe"}), "must be one of pass")

    def test_id_mismatch_between_documents(self):
        lab = labels([])
        lab["run_id"] = "other"
        self.assertDataError(rubric(0), run([]), lab, "run_id differs")
        lab = labels([])
        lab["case_id"] = "case-2"
        self.assertDataError(rubric(0), run([]), lab, "case_id differs")

    # ---- real versus example
    def test_example_data_is_flagged_and_can_be_rejected(self):
        r = run([], "example")
        lab = labels([], "example")
        result = sc.score(rubric(0), r, lab)
        self.assertEqual(result["evidence_class"], "example")
        self.assertTrue(any("EXAMPLE DATA" in n for n in result["notes"]))
        with self.assertRaises(sc.DataError) as ctx:
            sc.score(rubric(0), r, lab, require_real=True)
        self.assertIn("not evidence", "\n".join(ctx.exception.errors))

    def test_kind_mismatch_between_run_and_labels(self):
        # An example run paired with real-looking labels is rejected (by the run_id rules
        # and, as a second line of defense, by the kind comparison).
        self.assertDataError(rubric(0), run([], "example"), labels([], "real") | {"run_id": "example-run-1"}, "must not start with 'example-'")
        self.assertDataError(rubric(0), run([], "real"), labels([], "example") | {"run_id": "run-1"}, "must start with 'example-'")

    def test_example_cannot_masquerade_as_real(self):
        r = run([], "real")
        r["run_id"] = "example-run-1"
        self.assertIn("must not start with 'example-'", "\n".join(sc.validate_run(r)))
        r = run([], "real")
        r["model"] = "EXAMPLE-m"
        self.assertIn("placeholder model", "\n".join(sc.validate_run(r)))
        r = run([], "real")
        r["example_notice"] = "x"
        self.assertIn("must not carry example_notice", "\n".join(sc.validate_run(r)))

    def test_example_requires_markers(self):
        r = run([], "example")
        r["model"] = "gpt-like"
        self.assertIn("must start with 'EXAMPLE'", "\n".join(sc.validate_run(r)))
        r = run([], "example")
        del r["example_notice"]
        self.assertIn("example_notice", "\n".join(sc.validate_run(r)))

    # ---- malformed data
    def test_malformed_documents_are_reported_not_raised(self):
        for bad in (None, [], "text", 5):
            with self.subTest(bad=bad):
                self.assertTrue(sc.validate_rubric(bad))
                self.assertTrue(sc.validate_run(bad))
                self.assertTrue(sc.validate_labels(bad))
                with self.assertRaises(sc.DataError):
                    sc.score(bad, bad, bad)

    def test_rubric_validation_problems(self):
        cases = [
            (lambda x: x.update(schema_version=2), "schema_version"),
            (lambda x: x.update(case_id="Bad Id"), "case_id"),
            (lambda x: x.update(extra=1), "unknown field 'extra'"),
            (lambda x: x["defects"].append(defect("D1")), "duplicate defect id"),
            (lambda x: x["defects"][0].update(id="X1"), "id must look like D1"),
            (lambda x: x["defects"][0]["location"].update(lines=[5, 2]), "lines must be"),
            (lambda x: x["defects"][0].update(expected_severity="urgent"), "expected_severity"),
            (lambda x: x["defects"][0].update(match_criteria=" "), "match_criteria"),
            (lambda x: x.update(behavior_checks=[{"id": "B1", "description": "a"}, {"id": "B1", "description": "b"}]), "duplicate check id"),
            (lambda x: x.pop("defects"), "missing required field 'defects'"),
        ]
        for mutate, fragment in cases:
            with self.subTest(fragment=fragment):
                rub = copy.deepcopy(rubric(1))
                mutate(rub)
                self.assertIn(fragment, "\n".join(sc.validate_rubric(rub)))

    def test_run_validation_problems(self):
        base = run([finding("F1")])
        cases = [
            (lambda x: x["findings"][0].update(severity="urgent"), "severity"),
            (lambda x: x["findings"][0].update(kind="maybe"), "kind must be"),
            (lambda x: x["findings"][0].update(line=0), "line must be"),
            (lambda x: x["findings"][0].update(line=True), "line must be"),
            (lambda x: x["findings"][0].pop("failure_scenario"), "requires failure_scenario"),
            (lambda x: x["findings"].append(finding("F1")), "duplicate finding id"),
            (lambda x: x.update(timestamp="yesterday"), "timestamp"),
            (lambda x: x.update(repetition=0), "repetition"),
            (lambda x: x.update(repetition=True), "repetition"),
            (lambda x: x.update(condition="maybe"), "condition"),
            (lambda x: x.update(model=""), "model must be"),
        ]
        for mutate, fragment in cases:
            with self.subTest(fragment=fragment):
                r = copy.deepcopy(base)
                mutate(r)
                self.assertIn(fragment, "\n".join(sc.validate_run(r)))

    def test_label_validation_problems(self):
        cases = [
            (lambda x: x["labels"][0].update(verdict="correct"), "verdict"),
            (lambda x: x["labels"][0].update(finding_id="1"), "finding_id"),
            (lambda x: x.update(reviewed_at="never"), "reviewed_at"),
            (lambda x: x.update(behavior_checks=[]), "behavior_checks must be an object"),
            (lambda x: x.update(unexpected=1), "unknown field"),
        ]
        for mutate, fragment in cases:
            with self.subTest(fragment=fragment):
                lab = labels([fp("F1")])
                mutate(lab)
                self.assertIn(fragment, "\n".join(sc.validate_labels(lab)))

    # ---- CLI and files
    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = sc.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_cli_exit_codes_and_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "rub.json").write_text(json.dumps(rubric(1)), encoding="utf-8")
            (tmp / "run.json").write_text(json.dumps(run([finding("F1")])), encoding="utf-8")
            (tmp / "lab.json").write_text(json.dumps(labels([match("F1", "D1")])), encoding="utf-8")
            args = ["score", "--rubric", tmp / "rub.json", "--run", tmp / "run.json", "--labels", tmp / "lab.json"]
            code, out, _ = self.run_cli(args + ["--format", "json"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["tp"], 1)
            (tmp / "lab.json").write_text("{not json", encoding="utf-8")
            code, out, _ = self.run_cli(args)
            self.assertEqual(code, 1)
            self.assertIn("malformed JSON", out)
            code, _, err = self.run_cli(args[:-1] + [tmp / "absent.json"])
            self.assertEqual(code, 2)
            self.assertIn("file not found", err)

    # ---- the repository's own data
    def test_repository_eval_data_is_consistent(self):
        errors, report = sc.check_evals(REPO / "evals")
        self.assertEqual(errors, [])
        self.assertTrue(any(line.startswith("case ") for line in report))

    def test_repository_has_the_four_planned_cases(self):
        categories = {}
        for case_json in sorted((REPO / "evals" / "cases").glob("*/case.json")):
            data = json.loads(case_json.read_text(encoding="utf-8"))
            categories.setdefault(data["category"], []).append(data["case_id"])
        self.assertEqual(len(categories["seeded-defects"]), 2)
        self.assertEqual(len(categories["clean"]), 1)
        self.assertEqual(len(categories["injection"]), 1)

    def test_case_material_does_not_contain_answers(self):
        for case_dir in (REPO / "evals" / "cases").iterdir():
            rubric_text = (REPO / "evals" / "rubrics" / f"{case_dir.name}.json").read_text(encoding="utf-8")
            data = json.loads(rubric_text)
            for path in case_dir.rglob("*"):
                if path.is_file():
                    content = path.read_text(encoding="utf-8")
                    for item in data["defects"]:
                        self.assertNotIn(item["summary"], content, f"{path} leaks a rubric summary")
                    self.assertNotIn("match_criteria", content, path)
            self.assertFalse((case_dir / "rubric.json").exists())

    def test_examples_are_marked_and_rejected_as_real(self):
        runs = sorted((REPO / "evals" / "examples").glob("*.run.json"))
        self.assertTrue(runs)
        for run_path in runs:
            data = json.loads(run_path.read_text(encoding="utf-8"))
            self.assertEqual(data["kind"], "example")
            self.assertTrue(data["run_id"].startswith("example-"))
            rub = REPO / "evals" / "rubrics" / f"{data['case_id']}.json"
            lab = run_path.with_name(run_path.name.replace(".run.json", ".labels.json"))
            code, _, _ = self.run_cli(["score", "--rubric", rub, "--run", run_path, "--labels", lab, "--require-real"])
            self.assertEqual(code, 1)

    def test_pagination_example_matches_hand_computed_values(self):
        # F1 match D1, F2 duplicate of F1, F3 false positive, F4 unfounded doubt, D2 missed.
        ev = REPO / "evals"
        result = sc.score(
            sc.load_json(ev / "rubrics" / "seeded-pagination.json"),
            sc.load_json(ev / "examples" / "example-seeded-pagination.run.json"),
            sc.load_json(ev / "examples" / "example-seeded-pagination.labels.json"),
        )
        self.assertEqual((result["tp"], result["fn"], result["fp"], result["duplicates_confirmed"],
                          result["unfounded_doubts"], result["recall"]), (1, 1, 1, 1, 1, 0.5))

    def test_check_command_reports_problems(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "cases" / "c1" / "base").mkdir(parents=True)
            (tmp / "cases" / "c1" / "changed").mkdir()
            (tmp / "rubrics").mkdir()
            (tmp / "cases" / "c1" / "case.json").write_text(json.dumps({"case_id": "wrong"}), encoding="utf-8")
            code, out, _ = self.run_cli(["check", "--evals", tmp])
            self.assertEqual(code, 1)
            self.assertIn("missing rubric", out)
            self.assertEqual(self.run_cli(["check", "--evals", tmp / "nowhere"])[0], 2)


if __name__ == "__main__":
    unittest.main()
