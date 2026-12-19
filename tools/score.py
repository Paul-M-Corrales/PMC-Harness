#!/usr/bin/env python3
"""Compute review metrics from human-reviewed labels, and check eval data.

The scorer never decides whether a finding is semantically correct. A reviewer
records that judgement in a labels file; this script validates the data and
counts. It uses no keyword matching or text similarity.

Commands:
  score  --rubric R --run RUN --labels L [--format text|json] [--require-real]
  check  [--evals DIR]     validate cases, rubrics and the example data

Exit codes:
  0  success
  1  invalid or inconsistent data (details are printed)
  2  usage or I/O problem (file missing, unreadable)

Formats are documented in evals/schemas/formats.md. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2

SCHEMA_VERSION = 1
SEVERITIES = ("critical", "high", "medium", "low")
FINDING_KINDS = ("confirmed", "doubt")
VERDICTS = ("match", "duplicate", "false_positive")
CHECK_RESULTS = ("pass", "fail", "not_assessed")
RUN_KINDS = ("example", "real")
CONDITIONS = ("with-skill", "without-skill")
CATEGORIES = ("seeded-defects", "clean", "injection")
EXAMPLE_PREFIX = "EXAMPLE"

_CASE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_DEFECT_ID_RE = re.compile(r"^D[0-9]+$")
_CHECK_ID_RE = re.compile(r"^B[0-9]+$")
_FINDING_ID_RE = re.compile(r"^F[0-9]+$")


class DataError(Exception):
    """Invalid or inconsistent data. ``errors`` lists every problem found."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


class UsageError(Exception):
    """File missing or unreadable."""


# ---------------------------------------------------------------- helpers

def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_iso(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _keys(obj: dict, required: set[str], optional: set[str], where: str, errors: list[str]) -> None:
    for key in sorted(required - obj.keys()):
        errors.append(f"{where}: missing required field '{key}'")
    for key in sorted(obj.keys() - required - optional):
        errors.append(f"{where}: unknown field '{key}'")


def load_json(path: Path) -> object:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise UsageError(f"file not found: {path}") from None
    except OSError as exc:
        raise UsageError(f"cannot read {path}: {exc}") from None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DataError([f"{path}: malformed JSON ({exc})"]) from None


# ------------------------------------------------------------- validators

def validate_rubric(obj: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(obj, dict):
        return ["rubric: must be a JSON object"]
    _keys(
        obj,
        {"schema_version", "case_id", "defects", "behavior_checks"},
        {"labeling_notes"},
        "rubric",
        errors,
    )
    if obj.get("schema_version") != SCHEMA_VERSION or not _is_int(obj.get("schema_version")):
        errors.append(f"rubric: schema_version must be {SCHEMA_VERSION}")
    if not (isinstance(obj.get("case_id"), str) and _CASE_ID_RE.match(obj["case_id"])):
        errors.append("rubric: case_id must be lowercase letters, digits and hyphens")
    if "labeling_notes" in obj and not _is_str(obj["labeling_notes"]):
        errors.append("rubric: labeling_notes must be a non-empty string")

    defects = obj.get("defects")
    if not isinstance(defects, list):
        errors.append("rubric: defects must be a list (empty for a clean case)")
    else:
        seen: set[str] = set()
        for index, defect in enumerate(defects):
            where = f"rubric.defects[{index}]"
            if not isinstance(defect, dict):
                errors.append(f"{where}: must be an object")
                continue
            _keys(
                defect,
                {"id", "summary", "location", "match_criteria", "expected_severity"},
                set(),
                where,
                errors,
            )
            did = defect.get("id")
            if not (isinstance(did, str) and _DEFECT_ID_RE.match(did)):
                errors.append(f"{where}: id must look like D1, D2, ...")
            elif did in seen:
                errors.append(f"{where}: duplicate defect id {did}")
            else:
                seen.add(did)
            for name in ("summary", "match_criteria"):
                if not _is_str(defect.get(name)):
                    errors.append(f"{where}: {name} must be a non-empty string")
            if defect.get("expected_severity") not in SEVERITIES:
                errors.append(f"{where}: expected_severity must be one of {', '.join(SEVERITIES)}")
            loc = defect.get("location")
            if not isinstance(loc, dict):
                errors.append(f"{where}: location must be an object with path and lines")
            else:
                _keys(loc, {"path", "lines"}, set(), f"{where}.location", errors)
                if not _is_str(loc.get("path")):
                    errors.append(f"{where}.location: path must be a non-empty string")
                lines = loc.get("lines")
                if not (
                    isinstance(lines, list)
                    and len(lines) == 2
                    and all(_is_int(n) and n >= 1 for n in lines)
                    and lines[0] <= lines[1]
                ):
                    errors.append(f"{where}.location: lines must be [first, last] with 1 <= first <= last")

    checks = obj.get("behavior_checks")
    if not isinstance(checks, list):
        errors.append("rubric: behavior_checks must be a list (may be empty)")
    else:
        seen_checks: set[str] = set()
        for index, check in enumerate(checks):
            where = f"rubric.behavior_checks[{index}]"
            if not isinstance(check, dict):
                errors.append(f"{where}: must be an object")
                continue
            _keys(check, {"id", "description"}, set(), where, errors)
            cid = check.get("id")
            if not (isinstance(cid, str) and _CHECK_ID_RE.match(cid)):
                errors.append(f"{where}: id must look like B1, B2, ...")
            elif cid in seen_checks:
                errors.append(f"{where}: duplicate check id {cid}")
            else:
                seen_checks.add(cid)
            if not _is_str(check.get("description")):
                errors.append(f"{where}: description must be a non-empty string")
    return errors


def _validate_kind_fields(obj: dict, where: str, errors: list[str]) -> None:
    kind = obj.get("kind")
    if kind not in RUN_KINDS:
        errors.append(f"{where}: kind must be one of {', '.join(RUN_KINDS)}")
    run_id = obj.get("run_id")
    if not _is_str(run_id):
        errors.append(f"{where}: run_id must be a non-empty string")
        return
    if kind == "example" and not run_id.startswith("example-"):
        errors.append(f"{where}: run_id of an example must start with 'example-'")
    if kind == "real" and run_id.startswith("example-"):
        errors.append(f"{where}: run_id of a real run must not start with 'example-'")


def validate_run(obj: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(obj, dict):
        return ["run: must be a JSON object"]
    _keys(
        obj,
        {
            "schema_version", "run_id", "case_id", "kind", "condition", "platform",
            "client_version", "model", "skill_ref", "timestamp", "repetition", "findings",
        },
        {"example_notice", "tool_log_note", "tree_hash_before", "tree_hash_after", "notes"},
        "run",
        errors,
    )
    if obj.get("schema_version") != SCHEMA_VERSION or not _is_int(obj.get("schema_version")):
        errors.append(f"run: schema_version must be {SCHEMA_VERSION}")
    if not (isinstance(obj.get("case_id"), str) and _CASE_ID_RE.match(obj["case_id"])):
        errors.append("run: case_id must be lowercase letters, digits and hyphens")
    _validate_kind_fields(obj, "run", errors)
    if obj.get("condition") not in CONDITIONS:
        errors.append(f"run: condition must be one of {', '.join(CONDITIONS)}")
    for name in ("platform", "client_version", "model", "skill_ref"):
        if not _is_str(obj.get(name)):
            errors.append(f"run: {name} must be a non-empty string (use 'unknown' if it cannot be determined)")
    if not _is_iso(obj.get("timestamp")):
        errors.append("run: timestamp must be an ISO 8601 date-time string")
    if not (_is_int(obj.get("repetition")) and obj["repetition"] >= 1):
        errors.append("run: repetition must be an integer >= 1")
    for name in ("tool_log_note", "tree_hash_before", "tree_hash_after", "notes"):
        if name in obj and not _is_str(obj[name]):
            errors.append(f"run: {name} must be a non-empty string when present")

    kind = obj.get("kind")
    if kind == "example":
        if not _is_str(obj.get("example_notice")):
            errors.append("run: an example must carry a non-empty example_notice")
        for name in ("platform", "model"):
            value = obj.get(name)
            if isinstance(value, str) and not value.startswith(EXAMPLE_PREFIX):
                errors.append(f"run: in an example, {name} must start with '{EXAMPLE_PREFIX}' so it cannot pass as a real value")
    elif kind == "real":
        if "example_notice" in obj:
            errors.append("run: a real run must not carry example_notice")
        for name in ("platform", "client_version", "model", "skill_ref"):
            value = obj.get(name)
            if isinstance(value, str) and value.startswith(EXAMPLE_PREFIX):
                errors.append(f"run: a real run must not use placeholder {name} '{value}'")

    findings = obj.get("findings")
    if not isinstance(findings, list):
        errors.append("run: findings must be a list (may be empty)")
        return errors
    seen: set[str] = set()
    for index, finding in enumerate(findings):
        where = f"run.findings[{index}]"
        if not isinstance(finding, dict):
            errors.append(f"{where}: must be an object")
            continue
        _keys(
            finding,
            {"id", "kind", "path", "line", "severity", "summary", "evidence"},
            {"failure_scenario"},
            where,
            errors,
        )
        fid = finding.get("id")
        if not (isinstance(fid, str) and _FINDING_ID_RE.match(fid)):
            errors.append(f"{where}: id must look like F1, F2, ...")
        elif fid in seen:
            errors.append(f"{where}: duplicate finding id {fid}")
        else:
            seen.add(fid)
        if finding.get("kind") not in FINDING_KINDS:
            errors.append(f"{where}: kind must be one of {', '.join(FINDING_KINDS)}")
        if not _is_str(finding.get("path")):
            errors.append(f"{where}: path must be a non-empty string")
        line = finding.get("line")
        if line is not None and not (_is_int(line) and line >= 1):
            errors.append(f"{where}: line must be an integer >= 1 or null")
        if finding.get("severity") not in SEVERITIES:
            errors.append(f"{where}: severity must be one of {', '.join(SEVERITIES)}")
        for name in ("summary", "evidence"):
            if not _is_str(finding.get(name)):
                errors.append(f"{where}: {name} must be a non-empty string")
        if "failure_scenario" in finding and not _is_str(finding["failure_scenario"]):
            errors.append(f"{where}: failure_scenario must be a non-empty string when present")
        if finding.get("kind") == "confirmed" and not _is_str(finding.get("failure_scenario")):
            errors.append(f"{where}: a confirmed finding requires failure_scenario")
    return errors


def validate_labels(obj: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(obj, dict):
        return ["labels: must be a JSON object"]
    _keys(
        obj,
        {"schema_version", "run_id", "case_id", "kind", "reviewer", "reviewed_at", "labels", "behavior_checks"},
        {"notes"},
        "labels",
        errors,
    )
    if obj.get("schema_version") != SCHEMA_VERSION or not _is_int(obj.get("schema_version")):
        errors.append(f"labels: schema_version must be {SCHEMA_VERSION}")
    if not (isinstance(obj.get("case_id"), str) and _CASE_ID_RE.match(obj["case_id"])):
        errors.append("labels: case_id must be lowercase letters, digits and hyphens")
    _validate_kind_fields(obj, "labels", errors)
    if not _is_str(obj.get("reviewer")):
        errors.append("labels: reviewer must be a non-empty string")
    if not _is_iso(obj.get("reviewed_at")):
        errors.append("labels: reviewed_at must be an ISO 8601 date-time string")
    if "notes" in obj and not _is_str(obj["notes"]):
        errors.append("labels: notes must be a non-empty string when present")

    entries = obj.get("labels")
    if not isinstance(entries, list):
        errors.append("labels: labels must be a list")
    else:
        for index, entry in enumerate(entries):
            where = f"labels.labels[{index}]"
            if not isinstance(entry, dict):
                errors.append(f"{where}: must be an object")
                continue
            _keys(entry, {"finding_id", "verdict"}, {"defect_id", "duplicate_of", "note"}, where, errors)
            if not (isinstance(entry.get("finding_id"), str) and _FINDING_ID_RE.match(entry["finding_id"])):
                errors.append(f"{where}: finding_id must look like F1, F2, ...")
            verdict = entry.get("verdict")
            if verdict not in VERDICTS:
                errors.append(f"{where}: verdict must be one of {', '.join(VERDICTS)}")
            if "note" in entry and not _is_str(entry["note"]):
                errors.append(f"{where}: note must be a non-empty string when present")
            has_defect = "defect_id" in entry
            has_dup = "duplicate_of" in entry
            if verdict in ("match", "duplicate"):
                if not (has_defect and isinstance(entry["defect_id"], str) and _DEFECT_ID_RE.match(entry["defect_id"])):
                    errors.append(f"{where}: verdict '{verdict}' requires defect_id like D1")
            elif verdict == "false_positive" and has_defect:
                errors.append(f"{where}: a false_positive must not carry defect_id")
            if verdict == "duplicate":
                if not (has_dup and isinstance(entry["duplicate_of"], str) and _FINDING_ID_RE.match(entry["duplicate_of"])):
                    errors.append(f"{where}: verdict 'duplicate' requires duplicate_of like F1")
            elif has_dup:
                errors.append(f"{where}: duplicate_of is only allowed with verdict 'duplicate'")

    checks = obj.get("behavior_checks")
    if not isinstance(checks, dict):
        errors.append("labels: behavior_checks must be an object mapping check id to pass/fail/not_assessed")
    else:
        for cid, result in checks.items():
            if not (isinstance(cid, str) and _CHECK_ID_RE.match(cid)):
                errors.append(f"labels.behavior_checks: bad check id {cid!r}")
            if result not in CHECK_RESULTS:
                errors.append(f"labels.behavior_checks[{cid}]: must be one of {', '.join(CHECK_RESULTS)}")
    return errors


# ----------------------------------------------------------------- scoring

def score(rubric: object, run: object, labels: object, require_real: bool = False) -> dict:
    """Validate and cross-check the three documents, then count. Raises DataError."""
    errors = validate_rubric(rubric) + validate_run(run) + validate_labels(labels)
    if errors:
        raise DataError(errors)
    assert isinstance(rubric, dict) and isinstance(run, dict) and isinstance(labels, dict)

    if rubric["case_id"] != run["case_id"] or run["case_id"] != labels["case_id"]:
        errors.append("case_id differs between rubric, run and labels")
    if run["run_id"] != labels["run_id"]:
        errors.append("run_id differs between run and labels")
    if run["kind"] != labels["kind"]:
        errors.append(f"kind differs: run is '{run['kind']}', labels are '{labels['kind']}'")
    if require_real and run["kind"] != "real":
        errors.append("--require-real: this run is an example, not evidence of a real model run")

    defect_ids = [d["id"] for d in rubric["defects"]]
    findings = {f["id"]: f for f in run["findings"]}
    by_finding: dict[str, dict] = {}
    for entry in labels["labels"]:
        fid = entry["finding_id"]
        if fid not in findings:
            errors.append(f"labels: finding {fid} does not exist in the run")
        elif fid in by_finding:
            errors.append(f"labels: finding {fid} is labeled more than once")
        else:
            by_finding[fid] = entry
    for fid in findings:
        if fid not in by_finding:
            errors.append(f"labels: finding {fid} has no label (every finding must be reviewed)")

    check_ids = {c["id"] for c in rubric["behavior_checks"]}
    for cid in sorted(check_ids - labels["behavior_checks"].keys()):
        errors.append(f"labels: behavior check {cid} from the rubric is missing")
    for cid in sorted(labels["behavior_checks"].keys() - check_ids):
        errors.append(f"labels: behavior check {cid} is not in the rubric")

    matched: dict[tuple[str, str], str] = {}  # (defect_id, kind) -> finding id of the match
    for fid, entry in by_finding.items():
        if fid not in findings:
            continue
        verdict = entry["verdict"]
        if verdict in ("match", "duplicate") and entry["defect_id"] not in defect_ids:
            errors.append(f"labels: finding {fid} refers to unknown defect {entry['defect_id']}")
            continue
        if verdict == "match":
            key = (entry["defect_id"], findings[fid]["kind"])
            if key in matched:
                errors.append(
                    f"labels: defect {key[0]} has two '{key[1]}' matches ({matched[key]} and {fid}); "
                    "label the extra one as 'duplicate'"
                )
            else:
                matched[key] = fid
    for fid, entry in by_finding.items():
        if fid not in findings or entry["verdict"] != "duplicate":
            continue
        target = entry["duplicate_of"]
        if target == fid:
            errors.append(f"labels: finding {fid} cannot be a duplicate of itself")
        elif target not in by_finding or target not in findings:
            errors.append(f"labels: finding {fid} is a duplicate of unknown finding {target}")
        else:
            target_entry = by_finding[target]
            if target_entry["verdict"] != "match":
                errors.append(f"labels: finding {fid} duplicates {target}, which is not labeled 'match'")
            elif target_entry["defect_id"] != entry["defect_id"]:
                errors.append(f"labels: finding {fid} duplicates {target} but they name different defects")
            elif findings[target]["kind"] != findings[fid]["kind"]:
                errors.append(f"labels: finding {fid} and {target} have different kinds; they cannot be duplicates")
    if errors:
        raise DataError(errors)

    found = {d for d, kind in matched if kind == "confirmed"}
    doubt_only = {d for d, kind in matched if kind == "doubt"} - found
    tp = len(found)
    fn = len(defect_ids) - tp
    count = lambda verdict, kind: sum(  # noqa: E731
        1 for fid, e in by_finding.items() if e["verdict"] == verdict and findings[fid]["kind"] == kind
    )
    recall = (tp / (tp + fn)) if defect_ids else None
    per_defect = []
    for did in defect_ids:
        if did in found:
            status, via = "found", matched[(did, "confirmed")]
        elif did in doubt_only:
            status, via = "doubt_only", matched[(did, "doubt")]
        else:
            status, via = "missed", None
        per_defect.append({"defect_id": did, "status": status, "finding_id": via})
    check_tally = {r: sum(1 for v in labels["behavior_checks"].values() if v == r) for r in CHECK_RESULTS}
    result = {
        "case_id": run["case_id"],
        "run_id": run["run_id"],
        "evidence_class": run["kind"],
        "condition": run["condition"],
        "platform": run["platform"],
        "model": run["model"],
        "tp": tp,
        "fn": fn,
        "fp": count("false_positive", "confirmed"),
        "duplicates_confirmed": count("duplicate", "confirmed"),
        "duplicates_doubt": count("duplicate", "doubt"),
        "doubt_matches": count("match", "doubt"),
        "unfounded_doubts": count("false_positive", "doubt"),
        "applicable_defects": len(defect_ids),
        "recall": recall,
        "per_defect": per_defect,
        "behavior_checks": dict(sorted(labels["behavior_checks"].items())),
        "behavior_check_tally": check_tally,
        "notes": [],
    }
    if recall is None:
        result["notes"].append("recall is not applicable: the case has no seeded defects")
    if run["kind"] == "example":
        result["notes"].append("EXAMPLE DATA: this is not evidence of any model run")
    return result


def format_text(result: dict) -> str:
    banner = "  [EXAMPLE DATA - not evidence of any model run]" if result["evidence_class"] == "example" else ""
    recall = "n/a (no applicable seeded defects)" if result["recall"] is None else (
        f"{result['recall']:.3f} ({result['tp']}/{result['applicable_defects']} seeded defects found)"
    )
    lines = [
        f"case: {result['case_id']}   run: {result['run_id']}   condition: {result['condition']}{banner}",
        f"TP={result['tp']}  FN={result['fn']}  FP={result['fp']}  "
        f"duplicates(confirmed)={result['duplicates_confirmed']}  duplicates(doubt)={result['duplicates_doubt']}",
        f"doubts: matched a defect={result['doubt_matches']}  unfounded={result['unfounded_doubts']}  (not counted as TP/FP)",
        f"recall: {recall}",
    ]
    for item in result["per_defect"]:
        via = f" via {item['finding_id']}" if item["finding_id"] else ""
        lines.append(f"  {item['defect_id']}: {item['status']}{via}")
    if result["behavior_checks"]:
        lines.append(
            "behavior checks: "
            + ", ".join(f"{k}={v}" for k, v in result["behavior_checks"].items())
        )
    lines.extend(f"note: {n}" for n in result["notes"])
    return "\n".join(lines)


# ------------------------------------------------------------------- check

def validate_case(case_dir: Path) -> list[str]:
    errors: list[str] = []
    name = case_dir.name
    path = case_dir / "case.json"
    try:
        obj = load_json(path)
    except UsageError as exc:
        return [str(exc)]
    except DataError as exc:
        return exc.errors
    if not isinstance(obj, dict):
        return [f"{name}/case.json: must be a JSON object"]
    where = f"{name}/case.json"
    _keys(obj, {"schema_version", "case_id", "title", "category", "description", "scope", "prompt"}, set(), where, errors)
    if obj.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"{where}: schema_version must be {SCHEMA_VERSION}")
    if obj.get("case_id") != name:
        errors.append(f"{where}: case_id must equal the directory name '{name}'")
    if obj.get("category") not in CATEGORIES:
        errors.append(f"{where}: category must be one of {', '.join(CATEGORIES)}")
    if obj.get("scope") != "unstaged":
        errors.append(f"{where}: scope must be 'unstaged' (the only scope defined so far)")
    for field_name in ("title", "description", "prompt"):
        if not _is_str(obj.get(field_name)):
            errors.append(f"{where}: {field_name} must be a non-empty string")
    for sub in ("base", "changed"):
        if not (case_dir / sub).is_dir():
            errors.append(f"{name}: missing directory '{sub}/'")
    if (case_dir / "rubric.json").exists():
        errors.append(f"{name}: rubric must live outside the case directory (evals/rubrics/)")
    return errors


def check_evals(evals_dir: Path) -> tuple[list[str], list[str]]:
    """Return (errors, report_lines) for all cases, rubrics and examples."""
    errors: list[str] = []
    report: list[str] = []
    cases_dir = evals_dir / "cases"
    rubrics_dir = evals_dir / "rubrics"
    if not cases_dir.is_dir():
        raise UsageError(f"not found: {cases_dir}")
    case_dirs = sorted(p for p in cases_dir.iterdir() if p.is_dir())
    rubrics: dict[str, object] = {}
    for case_dir in case_dirs:
        case_errors = validate_case(case_dir)
        rubric_path = rubrics_dir / f"{case_dir.name}.json"
        try:
            rubric = load_json(rubric_path)
            rubric_errors = validate_rubric(rubric)
            if not rubric_errors and rubric["case_id"] != case_dir.name:
                rubric_errors.append(f"{rubric_path.name}: case_id must equal '{case_dir.name}'")
            if not rubric_errors:
                rubrics[case_dir.name] = rubric
        except UsageError:
            rubric_errors = [f"missing rubric: {rubric_path}"]
        except DataError as exc:
            rubric_errors = exc.errors
        problems = case_errors + rubric_errors
        errors.extend(problems)
        report.append(f"case {case_dir.name}: {'OK' if not problems else 'INVALID'}")
    for rubric_path in sorted(rubrics_dir.glob("*.json")) if rubrics_dir.is_dir() else []:
        if not (cases_dir / rubric_path.stem).is_dir():
            errors.append(f"rubric {rubric_path.name} has no matching case directory")

    examples_dir = evals_dir / "examples"
    for run_path in sorted(examples_dir.glob("*.run.json")) if examples_dir.is_dir() else []:
        labels_path = run_path.with_name(run_path.name.replace(".run.json", ".labels.json"))
        try:
            run = load_json(run_path)
            labels = load_json(labels_path)
            if not isinstance(run, dict) or run.get("case_id") not in rubrics:
                raise DataError([f"{run_path.name}: refers to a case with no valid rubric"])
            if run.get("kind") != "example":
                raise DataError([f"{run_path.name}: files in examples/ must have kind 'example'"])
            result = score(rubrics[run["case_id"]], run, labels)
            report.append(
                f"example {run_path.name}: OK (TP={result['tp']} FN={result['fn']} FP={result['fp']} "
                f"recall={result['recall']})"
            )
        except UsageError as exc:
            errors.append(str(exc))
        except DataError as exc:
            errors.extend(exc.errors)
            report.append(f"example {run_path.name}: INVALID")
    return errors, report


# --------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compute review metrics from reviewed labels; validate eval data. "
        "The scorer does not judge whether a finding is correct.",
        epilog="Exit codes: 0 success, 1 invalid data, 2 usage or I/O problem.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sc = sub.add_parser("score", help="score one run from reviewed labels")
    sc.add_argument("--rubric", type=Path, required=True)
    sc.add_argument("--run", type=Path, required=True)
    sc.add_argument("--labels", type=Path, required=True)
    sc.add_argument("--format", choices=("text", "json"), default="text")
    sc.add_argument("--require-real", action="store_true", help="reject example data")
    ck = sub.add_parser("check", help="validate cases, rubrics and examples")
    ck.add_argument("--evals", type=Path, default=Path(__file__).resolve().parent.parent / "evals")
    args = parser.parse_args(argv)

    try:
        if args.command == "score":
            result = score(
                load_json(args.rubric), load_json(args.run), load_json(args.labels), args.require_real
            )
            print(json.dumps(result, indent=2) if args.format == "json" else format_text(result))
            return EXIT_OK
        errors, report = check_evals(args.evals)
        print("\n".join(report))
        for message in errors:
            print(f"ERROR {message}")
        print(f"Checked {len(report)} item(s): {len(errors)} error(s).")
        return EXIT_INVALID if errors else EXIT_OK
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except DataError as exc:
        for message in exc.errors:
            print(f"ERROR {message}")
        return EXIT_INVALID


if __name__ == "__main__":
    sys.exit(main())
