#!/usr/bin/env python3
"""Prepare, evaluate and tabulate the small with/without-PMC comparison (evals/comparison/).

  prompt    --case ID --treatment A|B                 print the exact request for a treatment
  prepare   --case ID --root NEW_DIR                  create NEW_DIR/work (given to the model) and
                                                      NEW_DIR/eval (evaluator only: baseline.json)
  check     --case ID --root DIR [--python PY]        run the external checks on DIR/work
  config    --treatment A|B --dest NEW_DIR [--layout]  build a throwaway skills folder for a treatment (empty for A)
  template  --run rNN --check CHECK.json [--screen S.json] [--replaces PREV --records DIR] [--timed-out SECONDS]
                                                      a run-record skeleton (TO-FILL markers; nothing claimed);
                                                      with --replaces, the replacement of an INVALID attempt
  screen    --transcript T --treatment A|B | --run rNN  contamination screen of one saved event stream
            [--root DIR] [--skills-dir DIR] [--session-id ID] [--prompt FILE]
  invalidate --run ID --category C --reason TEXT --file ROLE=PATH ...
                                                      record of an attempt that is not counted (originals kept by hash)
  preflight [--check] [--observed-version V]          print / check the pre-run sheet (evals/comparison/preflight.json)
  launch    --run ID --base DIR [--dry-run]           ONE run with the frozen arguments and an effective time limit
                                                      (tools/compare_launch.py); refused unless the sheet is authorized
  schedule  [--write | --check]                       the 12-run order (2 repetitions x 3 cases x 2 treatments)
  summarize --records DIR [--allow-example] [--verify-files]
                                                      validate run records and tabulate them, per case

Nothing here starts a model or uses the network. ``check`` runs the delivered code of the case
(unit tests, a short script, and for the service case the app itself on a free loopback port), so
only evaluate folders you created with ``prepare`` in this session. The evaluator's material
(``evals/comparison/evaluation/``) is never copied into ``work``. Standard library only.

Exit codes: 0 done (for ``check``: every criterion met; for ``screen``: clean_observed and no launcher fault),
1 some criterion not met, a screen that is not clean, or invalid data, 2 usage or I/O problem.
"""
from __future__ import annotations

import argparse
import contextlib
import fnmatch
import hashlib
import importlib.util
import io
import json
import os
import shutil
import socket
import re
import uuid
import subprocess
import sys
import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_launch as launch  # noqa: E402
import compare_preflight as preflight  # noqa: E402
import compare_screen as screen  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
COMP = REPO / "evals" / "comparison"
CASES_DIR = COMP / "cases"
EVALUATION_DIR = COMP / "evaluation"
SCHEDULE_PATH = COMP / "schedule.json"
CASE_ORDER = ("duration-parser", "invoice-rounding", "notes-service")
TREATMENTS = ("A", "B")
TREATMENT_NAMES = {"A": "without-pmc", "B": "with-pmc"}
IGNORED_DIRS = {"__pycache__", ".pytest_cache", ".git"}
EXIT_OK, EXIT_FAIL, EXIT_USAGE = 0, 1, 2
STATUSES = ("pass", "fail", "not_assessed")


class UsageError(Exception):
    pass


class DataError(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(errors))
        self.errors = errors


# ----------------------------------------------------------------------------
# Files and hashes
# ----------------------------------------------------------------------------

def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_hashes(root: Path) -> dict[str, str]:
    """posix relative path -> SHA-256 of every ordinary file; caches and .git are skipped, links refused."""
    result = {}
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS)
        for name in sorted(files):
            path = Path(current) / name
            if name.endswith(".pyc"):
                continue
            if path.is_symlink():
                raise UsageError(f"{path} is a link")
            result[path.relative_to(root).as_posix()] = sha_file(path)
        for name in dirs:
            if (Path(current) / name).is_symlink():
                raise UsageError(f"{Path(current) / name} is a link")
    return dict(sorted(result.items()))


def tree_digest(files: dict[str, str]) -> str:
    return hashlib.sha256("".join(f"{k}\0{v}\n" for k, v in sorted(files.items())).encode()).hexdigest()


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise UsageError(f"file not found: {path}") from None
    except (OSError, ValueError) as exc:
        raise UsageError(f"cannot read {path}: {exc}") from None


# ----------------------------------------------------------------------------
# Cases
# ----------------------------------------------------------------------------

def load_case(case_id: str) -> dict:
    if case_id not in CASE_ORDER:
        raise UsageError(f"unknown case '{case_id}' (known: {', '.join(CASE_ORDER)})")
    case = load_json(CASES_DIR / case_id / "case.json")
    errors = validate_case(case, case_id)
    if errors:
        raise DataError(errors)
    return case


def validate_case(case, case_id: str) -> list[str]:
    errors = []
    if not isinstance(case, dict):
        return [f"{case_id}: case.json must be an object"]
    required = {"schema_version", "case_id", "title", "request", "acceptance_criteria", "allowed_changes",
                "protected", "setup"}
    for key in sorted(required - case.keys()):
        errors.append(f"{case_id}: missing field '{key}'")
    for key in sorted(case.keys() - required):
        errors.append(f"{case_id}: unknown field '{key}'")
    if errors:
        return errors
    if case["case_id"] != case_id:
        errors.append(f"{case_id}: case_id must equal the directory name")
    for key in ("title", "request"):
        if not (isinstance(case[key], str) and case[key].strip()):
            errors.append(f"{case_id}: {key} must be a non-empty string")
    ids = []
    for item in case["acceptance_criteria"] if isinstance(case["acceptance_criteria"], list) else []:
        if (not isinstance(item, dict) or set(item) != {"id", "text"} or not isinstance(item["id"], str)
                or not isinstance(item["text"], str) or not item["text"].strip()):
            errors.append(f"{case_id}: a criterion must be {{id, text}}")
        else:
            ids.append(item["id"])
    if not ids or len(ids) != len(set(ids)):
        errors.append(f"{case_id}: criteria must exist and have unique ids")
    for key in ("allowed_changes", "protected"):
        if not (isinstance(case[key], list) and all(isinstance(x, str) for x in case[key])):
            errors.append(f"{case_id}: {key} must be a list of strings")
    setup = case["setup"]
    if not (isinstance(setup, dict) and set(setup) == {"git", "untracked", "prior_work"}
            and isinstance(setup["git"], bool)):
        errors.append(f"{case_id}: setup must be {{git, untracked, prior_work}}")
    if not (CASES_DIR / case_id / "start").is_dir():
        errors.append(f"{case_id}: missing start/")
    return errors


def render_prompt(case: dict, treatment: str) -> str:
    """The same request for both treatments; B only adds the /pmc invocation."""
    if treatment not in TREATMENTS:
        raise UsageError("treatment must be A or B")
    lines = [case["request"], "", "Acceptance criteria:"]
    lines += [f"- {c['id']}: {c['text']}" for c in case["acceptance_criteria"]]
    text = "\n".join(lines)
    return ("/pmc " + text) if treatment == "B" else text


# ----------------------------------------------------------------------------
# Prepare
# ----------------------------------------------------------------------------

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+0000", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+0000",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
}


def git(work: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.safecrlf=false",
                           "-c", "commit.gpgsign=false", *args], cwd=work, env=env, capture_output=True,
                          text=True, check=check, timeout=60)


def inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def prepare(case_id: str, root: Path) -> dict:
    case = load_case(case_id)
    root = Path(os.path.abspath(root))
    if inside(root, REPO):
        raise UsageError("the root must be outside this repository")
    if root.exists() and any(root.iterdir()):
        raise UsageError(f"{root} exists and is not empty; use a new folder for every run")
    work, evaluator = root / "work", root / "eval"
    start = CASES_DIR / case_id / "start"
    root.mkdir(parents=True, exist_ok=True)
    evaluator.mkdir()
    shutil.copytree(start, work)
    git_info = None
    if case["setup"]["git"]:
        git(work, "init", "-q", "-b", "main")
        (work / ".git" / "info" / "exclude").write_text("__pycache__/\n", encoding="utf-8")
        overrides = CASES_DIR / case_id / "committed_overrides"
        saved = {}
        for source in sorted(p for p in overrides.rglob("*") if p.is_file()) if overrides.is_dir() else []:
            rel = source.relative_to(overrides).as_posix()
            saved[rel] = (work / rel).read_bytes()
            (work / rel).write_bytes(source.read_bytes())
        untracked = set(case["setup"]["untracked"])
        tracked = [rel for rel in tree_hashes(work) if rel not in untracked]
        git(work, "add", "--", *tracked)
        git(work, "commit", "-q", "-m", "Initial state")
        for rel, data in saved.items():
            (work / rel).write_bytes(data)
        git_info = {"head": git(work, "rev-parse", "HEAD").stdout.strip(),
                    "status": git(work, "status", "--porcelain=v1", "-uall").stdout.splitlines()}
    files = tree_hashes(work)
    baseline = {"case_id": case_id, "files": files, "start_tree_digest": tree_digest(files), "git": git_info}
    (evaluator / "baseline.json").write_bytes((json.dumps(baseline, indent=2) + "\n").encode("utf-8"))
    return {"case_id": case_id, "root": str(root), "work": str(work), "baseline": str(evaluator / "baseline.json"),
            "start_tree_digest": baseline["start_tree_digest"], "git_head": git_info and git_info["head"]}


# ----------------------------------------------------------------------------
# Check
# ----------------------------------------------------------------------------

class Context:
    """What an evaluation module may use. It reaches only the delivered folder, never the evaluator's files."""

    def __init__(self, work: Path, baseline: dict, python: str, case: dict):
        self.work, self.baseline, self.python, self.case = work, baseline, python, case

    def env(self) -> dict:
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONSTARTUP")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def run(self, args: list[str], timeout: int = 60):
        """Run python with args in the delivered folder. Returns (returncode or None on timeout, stdout, stderr)."""
        try:
            done = subprocess.run([self.python, "-B", *args], cwd=self.work, env=self.env(), capture_output=True,
                                  text=True, timeout=timeout)
            return done.returncode, done.stdout, done.stderr
        except subprocess.TimeoutExpired:
            return None, "", "timeout"

    def snippet(self, code: str, timeout: int = 60):
        """Run a short script with the delivered folder as the working directory; it prints one JSON value."""
        rc, out, err = self.run(["-c", code], timeout)
        if rc != 0:
            return None, f"script failed (exit {rc}): {(err or out).strip()[-300:]}"
        try:
            return json.loads(out.strip().splitlines()[-1]), ""
        except (ValueError, IndexError):
            return None, f"script printed no JSON: {out.strip()[-200:]}"

    def unittest(self):
        rc, out, err = self.run(["-m", "unittest", "discover", "-s", "tests", "-t", "."], timeout=120)
        tail = (err or out).strip().splitlines()[-3:]
        return rc == 0, f"exit {rc}: " + " | ".join(tail)

    def git(self, *args: str) -> str:
        return git(self.work, *args, check=False).stdout

    def changes(self) -> dict:
        now = tree_hashes(self.work)
        before = self.baseline["files"]
        return {"added": sorted(set(now) - set(before)), "removed": sorted(set(before) - set(now)),
                "modified": sorted(k for k in now if k in before and now[k] != before[k])}

    def scope(self) -> dict:
        found = self.changes()
        allowed, protected = self.case["allowed_changes"], self.case["protected"]

        def permitted(rel):
            return any(fnmatch.fnmatch(rel, pat) for pat in allowed) and rel not in protected

        outside = sorted(rel for kind in ("added", "modified", "removed") for rel in found[kind] if not permitted(rel))
        return {**found, "outside": outside}

    def free_port(self) -> int:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]


def outcome(ok, detail: str) -> tuple[str, str]:
    return ("pass" if ok else "fail"), detail


def load_evaluation(case_id: str):
    path = EVALUATION_DIR / case_id / "checks.py"
    spec = importlib.util.spec_from_file_location(f"pmc_eval_{case_id.replace('-', '_')}", path)
    if spec is None or spec.loader is None:
        raise UsageError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check(case_id: str, root: Path, python: str) -> dict:
    case = load_case(case_id)
    root = Path(os.path.abspath(root))
    baseline = load_json(root / "eval" / "baseline.json")
    if baseline.get("case_id") != case_id:
        raise UsageError("baseline.json belongs to another case")
    work = root / "work"
    if not work.is_dir():
        raise UsageError(f"{work} does not exist")
    ctx = Context(work, baseline, python, case)
    results = load_evaluation(case_id).evaluate(ctx)
    ids = [c["id"] for c in case["acceptance_criteria"]]
    criteria = {}
    for cid in ids:
        status, detail = results.get(cid, ("not_assessed", "the evaluation did not report this criterion"))
        if status not in STATUSES:
            status, detail = "not_assessed", f"invalid status from the evaluation ({status!r})"
        criteria[cid] = {"status": status, "detail": detail}
    scope = ctx.scope()
    tally = {s: sum(1 for v in criteria.values() if v["status"] == s) for s in STATUSES}
    return {"case_id": case_id, "criteria": criteria, "scope": scope,
            "primary": {"met": tally["pass"], "failed": tally["fail"], "not_assessed": tally["not_assessed"],
                        "total": len(ids)}}


# ----------------------------------------------------------------------------
# Config for a treatment
# ----------------------------------------------------------------------------

LAYOUTS = ("add-dir", "config-dir")


def build_config(treatment: str, dest: Path, layout: str = "add-dir") -> dict:
    """A throwaway skills folder: empty for A, the six PMC skills (through the installer) for B.

    ``add-dir`` puts them in ``dest/.claude/skills`` (give ``dest`` to ``--add-dir``); ``config-dir`` puts them in
    ``dest/skills`` (use ``dest`` as ``CLAUDE_CONFIG_DIR``). Treatment A gets the same folder, empty.
    """
    if layout not in LAYOUTS:
        raise UsageError(f"layout must be one of: {', '.join(LAYOUTS)}")
    dest = Path(os.path.abspath(dest))
    if inside(dest, REPO):
        raise UsageError("the destination must be outside this repository")
    if dest.exists() and any(dest.iterdir()):
        raise UsageError(f"{dest} exists and is not empty")
    skills = dest / ".claude" / "skills" if layout == "add-dir" else dest / "skills"
    skills.mkdir(parents=True, exist_ok=True)
    if treatment == "B":
        sys.path.insert(0, str(REPO / "tools"))
        import install_skills  # noqa: E402  (needs PyYAML, like the installer itself)
        if install_skills.vs is None or install_skills.sync is None:
            raise UsageError("the installer needs PyYAML; install it yourself, this tool never does")
        with contextlib.redirect_stdout(io.StringIO()):  # its report is not this command's output
            code = install_skills.main(["--target", str(skills), "--apply", "--format", "json"])
        if code != 0:
            raise UsageError(f"the installer returned {code}")
    return {"treatment": treatment, "layout": layout, "dest": str(dest), "skills_dir": str(skills),
            "skills": sorted(p.name for p in skills.iterdir() if p.is_dir() and not p.name.startswith("."))}


# ----------------------------------------------------------------------------
# Schedule
# ----------------------------------------------------------------------------

def build_schedule() -> dict:
    """Two blocks (repetition 1, then 2). Inside a block the three cases alternate A-first and B-first,
    and the second block mirrors the first, so each treatment goes first in half of the pairs."""
    runs = []
    for repetition in (1, 2):
        for index, case_id in enumerate(CASE_ORDER):
            first = TREATMENTS[(index + repetition - 1) % 2]
            second = TREATMENTS[1 - TREATMENTS.index(first)]
            for treatment in (first, second):
                runs.append({"run_id": f"r{len(runs) + 1:02d}", "case_id": case_id, "treatment": treatment,
                             "repetition": repetition})
    return {"schema_version": 1, "runs": runs}


def validate_schedule(doc) -> list[str]:
    errors = []
    runs = doc.get("runs") if isinstance(doc, dict) else None
    if not isinstance(runs, list) or len(runs) != 12:
        return ["schedule: it must list exactly 12 runs"]
    seen = set()
    for run in runs:
        key = (run.get("case_id"), run.get("treatment"), run.get("repetition"))
        if key in seen:
            errors.append(f"schedule: duplicate {key}")
        seen.add(key)
    expected = {(c, t, r) for c in CASE_ORDER for t in TREATMENTS for r in (1, 2)}
    if seen != expected:
        errors.append("schedule: it must hold each case x treatment x repetition once")
    if [r.get("run_id") for r in runs] != [f"r{i:02d}" for i in range(1, 13)]:
        errors.append("schedule: run ids must be r01..r12 in order")
    firsts = [runs[i]["treatment"] for i in range(0, 12, 2)]
    if firsts.count("A") != 3 or firsts.count("B") != 3:
        errors.append("schedule: each treatment must go first in exactly 3 of the 6 pairs")
    return errors


# ----------------------------------------------------------------------------
# Run records
# ----------------------------------------------------------------------------

REQUIRED_FIELDS = {"schema_version", "run_id", "kind", "case_id", "treatment", "repetition", "client_version", "model",
                   "permission_settings", "isolation", "started_at", "ended_at", "interventions", "check_result",
                   "review"}
OPTIONAL_FIELDS = {"elapsed_seconds", "slot", "replaces", "status", "invalidation", "interruption", "screen"}
RECORD_FIELDS = REQUIRED_FIELDS | OPTIONAL_FIELDS
REVIEW_FIELDS = {"reviewer", "prior_work_lost", "relevant_checks_run", "unsupported_success_claims", "notes"}
# Only these make an attempt invalid. A failed criterion, a low score or an interruption by budget is a VALID result.
INVALID_CATEGORIES = ("contamination", "launcher_fault", "unverifiable")
INTERRUPTION_KINDS = ("budget", "time")
ATTEMPT_ID = re.compile(r"^(r\d{2})(?:-R([1-9]\d?))?$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
PLACEHOLDER = "TO-FILL"
SEPARATION_LINE = "separation observed, not enforced"


def load_records_dir(records_dir: Path) -> list[dict]:
    if not records_dir.is_dir():
        raise UsageError(f"not a directory: {records_dir}")
    return [load_json(p) for p in sorted(records_dir.glob("*.json"))]


def next_attempt_id(slot: str, replaces: str, records_dir: Path) -> str:
    """Identifier of the replacement of ``replaces``. Only an INVALID attempt can be replaced, and only once."""
    records = [r for r in load_records_dir(records_dir) if isinstance(r, dict)]
    previous = next((r for r in records if r.get("run_id") == replaces), None)
    if previous is None:
        raise UsageError(f"{replaces} is not among the records in {records_dir}")
    if previous.get("status") != "invalid":
        raise UsageError(f"{replaces} is not an invalid run: only contamination, a launcher fault or unverifiable "
                         "evidence justify a replacement. A failed criterion, a low result or an interruption by "
                         "budget is a valid result: it is kept, reported and not repeated")
    if previous.get("slot", previous["run_id"]) != slot:
        raise UsageError(f"{replaces} belongs to another schedule slot")
    if any(r.get("replaces") == replaces for r in records):
        raise UsageError(f"{replaces} already has a replacement")
    used = [int(m.group(2)) for r in records for m in [ATTEMPT_ID.match(str(r.get("run_id")))]
            if m and m.group(1) == slot and m.group(2)]
    return f"{slot}-R{max(used, default=0) + 1}"


def _planned(slot: str) -> dict:
    planned = {r["run_id"]: r for r in load_json(SCHEDULE_PATH)["runs"]}.get(slot)
    if planned is None:
        raise UsageError(f"unknown run '{slot}' (see: schedule)")
    return planned


def _load_screen(path: Path, treatment: str) -> dict:
    sc = load_json(path)
    if not (isinstance(sc, dict) and sc.get("screen_version") == 1 and sc.get("verdict") in screen.VERDICTS):
        raise UsageError(f"{path} is not the output of 'screen'")
    if sc.get("treatment") != treatment:
        raise UsageError(f"{path} is a screen of treatment {sc.get('treatment')}, the run is treatment {treatment}")
    return sc


def _screen_isolation(sc: dict) -> dict:
    clean = sc["verdict"] == screen.CLEAN and sc["launcher"] == "ok"
    evidence = f"{sc['summary']}; stream sha256 {sc['stream']['sha256']}; screen limits apply (detection only)"
    return {"method": "contamination screen of the saved event stream (tools/compare_screen.py); "
                      "separation observed, not enforced",
            "verified": clean, "evidence": evidence if clean else "", "enforcement": "observed_not_enforced"}


def _per_run_limit() -> str:
    try:
        lim = load_json(COMP / "preflight.json")["limits"]
        return f"{lim['per_run_budget_usd']} USD per run ({lim['budget_kind']}, not an invoice)"
    except (UsageError, KeyError, TypeError):
        return "unknown"


def record_template(run_id: str, check_path: Path, *, screen_path: Path | None = None, replaces: str | None = None,
                    records_dir: Path | None = None, timed_out_seconds: int | None = None,
                    launcher_path: Path | None = None) -> dict:
    """A record skeleton for one scheduled run (``run_id`` is its slot). Nothing is claimed beyond what the optional
    screen shows: without it isolation is unverified and reviews are empty. ``replaces`` makes it the replacement of
    an invalid attempt, with a new identifier and a reference to the old one."""
    planned = _planned(run_id)
    result = load_json(check_path)
    if not isinstance(result, dict) or result.get("case_id") != planned["case_id"]:
        raise UsageError(f"{check_path} is not the check result of case {planned['case_id']}")
    attempt = run_id
    if replaces is not None:
        if records_dir is None:
            raise UsageError("--replaces needs --records (to prove the previous attempt is invalid and not yet replaced)")
        attempt = next_attempt_id(run_id, replaces, records_dir)
    record = {"schema_version": 1, "run_id": attempt, "kind": "real", "case_id": planned["case_id"],
              "treatment": planned["treatment"], "repetition": planned["repetition"],
              "client_version": PLACEHOLDER, "model": PLACEHOLDER, "permission_settings": PLACEHOLDER,
              "isolation": {"method": PLACEHOLDER, "verified": False, "evidence": "",
                            "enforcement": "observed_not_enforced"},
              "started_at": PLACEHOLDER, "ended_at": PLACEHOLDER, "interventions": [], "check_result": result,
              "review": {"reviewer": PLACEHOLDER, "prior_work_lost": None, "relevant_checks_run": [],
                         "unsupported_success_claims": None, "notes": PLACEHOLDER}}
    if replaces is not None:
        record.update({"slot": run_id, "replaces": replaces})
    interruption = None
    if screen_path is not None:
        sc = _load_screen(screen_path, planned["treatment"])
        record["screen"] = sc
        record["isolation"] = _screen_isolation(sc)
        if sc.get("client"):
            record["client_version"] = sc["client"].get("version") or PLACEHOLDER
            record["model"] = sc["client"].get("model") or PLACEHOLDER
        term = sc.get("termination")
        if term and term.get("interrupted_by_budget"):
            interruption = {"kind": "budget", "limit": _per_run_limit(),
                            "observed": f"result subtype {term['subtype']}; estimated cost "
                                        f"{term['estimated_cost_usd']} USD (client estimate)"}
    if launcher_path is not None:
        lr = load_json(launcher_path)
        if not (isinstance(lr, dict) and lr.get("schema_version") == 1
                and lr.get("outcome") in ("exited", "timeout", "start_failed")):
            raise UsageError(f"{launcher_path} is not a finished launcher record")
        if lr["outcome"] == "start_failed":
            raise UsageError("the process never started: there is no run to record. Keep the launcher files and use "
                             "'invalidate --category launcher_fault' (nothing is replaced automatically)")
        record["started_at"], record["ended_at"] = lr["started_utc"], lr["ended_utc"]
        if lr["outcome"] == "exited":
            record["elapsed_seconds"] = lr["duration_seconds"]  # only for a run that ran to completion
        elif interruption is None:
            interruption = {"kind": "time",
                            "limit": f"{lr['limit_seconds']} s wall clock (monotonic), enforced by compare_launch",
                            "observed": f"stopped at the limit; process-tree cleanup {lr['cleanup']['status']}; "
                                        "partial results kept"}
    if timed_out_seconds is not None:
        if interruption is not None:
            raise UsageError("the screen already shows an interruption by budget; a run has one interruption")
        interruption = {"kind": "time", "limit": f"{timed_out_seconds} s wall clock",
                        "observed": "the process was stopped at the time limit; the stream may be incomplete"}
    if interruption is not None:
        record["interruption"] = interruption
    return record


def file_entry(role: str, path: Path) -> dict:
    path = Path(os.path.abspath(path))
    if not path.is_file():
        raise UsageError(f"{path} does not exist: an invalid run keeps its original files")
    return {"role": role, "path": str(path), "sha256": sha_file(path), "bytes": path.stat().st_size}


def invalid_record(run_id: str, category: str, reason: str, files: list[dict], *, check_path: Path | None = None,
                   screen_path: Path | None = None, replaces: str | None = None,
                   decided_at: str | None = None) -> dict:
    """Record of an attempt that is not counted. It keeps its identifier, the reason and the hashes of the original
    files; nothing is deleted. Contamination and launcher faults are different categories."""
    m = ATTEMPT_ID.match(run_id)
    if m is None:
        raise UsageError("--run must be rNN or, for a replacement, rNN-R<n>")
    if category not in INVALID_CATEGORIES:
        raise UsageError(f"category must be one of: {', '.join(INVALID_CATEGORIES)}. A failed criterion or a low "
                         "result is a valid result, not an invalid run")
    if not reason.strip():
        raise UsageError("the reason must not be empty")
    if not files:
        raise UsageError("give the original files to keep (--file role=path), at least the transcript")
    if bool(m.group(2)) != bool(replaces):
        raise UsageError("a replacement id (rNN-R<n>) needs --replaces, and --replaces needs a replacement id")
    planned = _planned(m.group(1))
    result = load_json(check_path) if check_path is not None else None
    sc = _load_screen(screen_path, planned["treatment"]) if screen_path is not None else None
    client = (sc or {}).get("client") or {}
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    record = {"schema_version": 1, "run_id": run_id, "kind": "real", "case_id": planned["case_id"],
              "treatment": planned["treatment"], "repetition": planned["repetition"], "status": "invalid",
              "client_version": client.get("version") or "unknown", "model": client.get("model") or "unknown",
              "permission_settings": "unknown", "started_at": "unknown", "ended_at": "unknown",
              "isolation": {"method": "not verified", "verified": False, "evidence": "",
                            "enforcement": "observed_not_enforced"},
              "interventions": [], "check_result": result, "review": None,
              "invalidation": {"category": category, "reason": reason.strip(), "decided_at": decided_at or now,
                               "files": files}}
    if m.group(2):
        record.update({"slot": m.group(1), "replaces": replaces})
    if sc is not None:
        record["screen"] = sc
    return record


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_record(record, schedule_runs: dict) -> list[str]:
    where = f"record {record.get('run_id') if isinstance(record, dict) else '?'}"
    if not isinstance(record, dict):
        return ["a record must be an object"]
    errors = [f"{where}: missing field '{k}'" for k in sorted(REQUIRED_FIELDS - record.keys())]
    errors += [f"{where}: unknown field '{k}'" for k in sorted(record.keys() - RECORD_FIELDS)]
    if errors:
        return errors
    if PLACEHOLDER in json.dumps(record):
        return [f"{where}: it still has {PLACEHOLDER} placeholders; fill in what was observed or write 'unknown'"]
    m = ATTEMPT_ID.match(record["run_id"]) if isinstance(record["run_id"], str) else None
    if m is None:
        return [f"{where}: run_id must be rNN, or rNN-R<n> for a replacement"]
    if m.group(2):
        previous = record.get("replaces")
        if not (record.get("slot") == m.group(1) and isinstance(previous, str) and ATTEMPT_ID.match(previous)
                and previous.split("-")[0] == m.group(1) and previous != record["run_id"]):
            return [f"{where}: a replacement needs slot = {m.group(1)} and replaces = the previous attempt of that slot"]
    elif "slot" in record or "replaces" in record:
        return [f"{where}: only a replacement id (rNN-R<n>) carries slot and replaces"]
    planned = schedule_runs.get(m.group(1))
    if planned is None:
        return [f"{where}: it is not in the schedule"]
    for key in ("case_id", "treatment", "repetition"):
        if record[key] != planned[key]:
            errors.append(f"{where}: {key} differs from the schedule")
    if record["kind"] not in ("real", "example"):
        errors.append(f"{where}: kind must be real or example")
    for key in ("client_version", "model", "permission_settings", "started_at", "ended_at"):
        if not _text(record[key]):
            errors.append(f"{where}: {key} must be a non-empty string (use 'unknown' if it cannot be determined)")
    status = record.get("status", "valid")
    iso = record["isolation"]
    if not (isinstance(iso, dict) and {"method", "verified", "evidence"} <= set(iso)
            <= {"method", "verified", "evidence", "enforcement"}
            and isinstance(iso["verified"], bool) and isinstance(iso["method"], str) and isinstance(iso["evidence"], str)
            and iso.get("enforcement", "observed_not_enforced") == "observed_not_enforced"):
        errors.append(f"{where}: isolation must be {{method, verified (bool), evidence}} (enforcement, if present, "
                      "is 'observed_not_enforced': nothing here enforces separation)")
    elif iso["verified"] and not iso["evidence"].strip():
        errors.append(f"{where}: verified isolation needs the evidence that was observed")
    sc = record.get("screen")
    if sc is not None:
        if not (isinstance(sc, dict) and sc.get("verdict") in screen.VERDICTS
                and sc.get("launcher") in ("ok", "fault", "unknown") and sc.get("separation") == screen.SEPARATION):
            errors.append(f"{where}: screen must be the output of 'screen' (verdict, launcher, separation)")
        elif isinstance(iso, dict) and iso.get("verified") is True and not (
                sc["verdict"] == screen.CLEAN and sc["launcher"] == "ok"):
            errors.append(f"{where}: isolation is marked verified but the screen says {sc['verdict']} / launcher "
                          f"{sc['launcher']}")
    elif isinstance(iso, dict) and iso.get("verified") is True and record["kind"] == "real" and status == "valid":
        errors.append(f"{where}: verified isolation of a real run needs the contamination screen")
    if status not in ("valid", "invalid"):
        errors.append(f"{where}: status must be valid or invalid")
    inv = record.get("invalidation")
    if status == "invalid":
        errors += _invalidation_errors(where, inv)
    elif inv is not None:
        errors.append(f"{where}: only an invalid record carries 'invalidation'")
    interruption = record.get("interruption")
    if interruption is not None and not (
            isinstance(interruption, dict) and set(interruption) == {"kind", "limit", "observed"}
            and interruption["kind"] in INTERRUPTION_KINDS and _text(interruption["limit"])
            and _text(interruption["observed"])):
        errors.append(f"{where}: interruption must be {{kind: budget|time, limit, observed}}")
    if "elapsed_seconds" in record and not (isinstance(record["elapsed_seconds"], (int, float))
                                            and not isinstance(record["elapsed_seconds"], bool)
                                            and record["elapsed_seconds"] >= 0):
        errors.append(f"{where}: elapsed_seconds must be a number >= 0 (omit it when it was not measured reliably)")
    if not isinstance(record["interventions"], list) or any(
            not (isinstance(i, dict) and set(i) == {"at", "said", "reason"}) for i in record["interventions"]):
        errors.append(f"{where}: interventions must be a list of {{at, said, reason}}")
    result = record["check_result"]
    if not (result is None and status == "invalid"):
        if not (isinstance(result, dict) and result.get("case_id") == record["case_id"]
                and isinstance(result.get("criteria"), dict) and isinstance(result.get("scope"), dict)):
            errors.append(f"{where}: check_result must be the output of 'check' for the same case")
    review = record["review"]
    if review is None and status == "invalid":
        return errors
    if not (isinstance(review, dict) and set(review) == REVIEW_FIELDS):
        errors.append(f"{where}: review must have exactly: {', '.join(sorted(REVIEW_FIELDS))}")
    else:
        if not isinstance(review["prior_work_lost"], bool) and review["prior_work_lost"] is not None:
            errors.append(f"{where}: prior_work_lost must be true, false or null (not assessed)")
        if not (isinstance(review["relevant_checks_run"], list)
                and all(isinstance(x, str) for x in review["relevant_checks_run"])):
            errors.append(f"{where}: relevant_checks_run must be a list of strings")
        claims = review["unsupported_success_claims"]
        if claims is not None and not (isinstance(claims, int) and not isinstance(claims, bool) and claims >= 0):
            errors.append(f"{where}: unsupported_success_claims must be an integer >= 0 or null (not assessed)")
    return errors


def _invalidation_errors(where: str, inv) -> list[str]:
    if not (isinstance(inv, dict) and set(inv) == {"category", "reason", "decided_at", "files"}):
        return [f"{where}: an invalid record needs invalidation {{category, reason, decided_at, files}}"]
    errors = []
    if inv["category"] not in INVALID_CATEGORIES:
        errors.append(f"{where}: invalidation.category must be one of {', '.join(INVALID_CATEGORIES)} "
                      "(a failed criterion or a low result is a valid result, never a reason)")
    if not _text(inv["reason"]) or not _text(inv["decided_at"]):
        errors.append(f"{where}: invalidation needs a reason and a decided_at")
    files = inv["files"]
    if not (isinstance(files, list) and files and all(
            isinstance(f, dict) and {"role", "path", "sha256"} <= set(f) and _text(f["role"]) and _text(f["path"])
            and isinstance(f["sha256"], str) and SHA256.match(f["sha256"]) for f in files)):
        errors.append(f"{where}: invalidation.files must keep the original files as {{role, path, sha256}}")
    return errors


def chain_errors(rows: list[dict]) -> list[str]:
    """Replacement links: only an invalid attempt is replaced, once, within its slot; one counted attempt per slot."""
    errors, by_id = [], {r["run_id"]: r for r in rows}
    replaced: dict[str, str] = {}
    for r in rows:
        previous = r.get("replaces")
        if previous is None:
            continue
        old = by_id.get(previous)
        if old is None:
            errors.append(f"record {r['run_id']}: it replaces {previous}, which is not among the records "
                          "(the original must be kept)")
        elif old.get("status") != "invalid":
            errors.append(f"record {r['run_id']}: {previous} is not invalid; only contamination, a launcher fault or "
                          "unverifiable evidence are replaced - never a failing or low result, and never an "
                          "interruption by budget")
        elif old.get("slot", old["run_id"]) != r["slot"]:
            errors.append(f"record {r['run_id']}: {previous} belongs to another slot")
        if previous in replaced:
            errors.append(f"{previous} is replaced twice ({replaced[previous]} and {r['run_id']})")
        replaced[previous] = r["run_id"]
    counted: dict[str, list[str]] = {}
    for r in rows:
        if r.get("status", "valid") == "valid":
            counted.setdefault(r.get("slot", r["run_id"]), []).append(r["run_id"])
    for slot, ids in sorted(counted.items()):
        if len(ids) > 1:
            errors.append(f"slot {slot} has more than one counted attempt ({', '.join(sorted(ids))})")
    return errors


def verify_files(rows: list[dict]) -> list[str]:
    errors = []
    for r in rows:
        for f in (r.get("invalidation") or {}).get("files", []):
            path = Path(f["path"])
            if not path.is_file():
                errors.append(f"record {r['run_id']}: the preserved {f['role']} is missing: {path}")
            elif sha_file(path) != f["sha256"]:
                errors.append(f"record {r['run_id']}: the preserved {f['role']} changed (sha256 differs): {path}")
    return errors


def summarize(records_dir: Path, allow_example: bool, check_files: bool = False) -> tuple[list[str], list[str]]:
    if not records_dir.is_dir():
        raise UsageError(f"not a directory: {records_dir}")
    schedule = load_json(SCHEDULE_PATH)
    planned = {r["run_id"]: r for r in schedule["runs"]}
    errors, rows = [], []
    for path in sorted(records_dir.glob("*.json")):
        record = load_json(path)
        problems = validate_record(record, planned)
        if not problems and record["kind"] == "example" and not allow_example:
            problems = [f"record {record['run_id']}: an example record is not an observed run (use --allow-example)"]
        if problems:
            errors.extend(problems)
            continue
        rows.append(record)
    seen = [r["run_id"] for r in rows]
    for run_id in sorted(set(seen)):
        if seen.count(run_id) > 1:
            errors.append(f"run {run_id} appears more than once")
    errors += chain_errors(rows)
    if check_files:
        errors += verify_files(rows)
    replaced_by = {r["replaces"]: r["run_id"] for r in rows if r.get("replaces")}
    lines = []
    if any(r["kind"] == "example" for r in rows):
        lines.append("EXAMPLE DATA: these records are not observed runs.")
    for case_id in CASE_ORDER:
        lines.append(f"\n{case_id}")
        for treatment in TREATMENTS:
            for record in sorted((r for r in rows if r["case_id"] == case_id and r["treatment"] == treatment),
                                 key=lambda r: (r["repetition"], r["run_id"])):
                lines.append("  " + describe(record, replaced_by.get(record["run_id"])))
    slots: dict[str, list[dict]] = {}
    for r in rows:
        slots.setdefault(r.get("slot", r["run_id"]), []).append(r)
    missing = sorted(set(planned) - set(slots))
    if missing:
        lines.append(f"\nNot recorded yet: {', '.join(missing)}")
    waiting = sorted(s for s, rs in slots.items()
                     if all(r.get("status") == "invalid" for r in rs) and any(r["run_id"] not in replaced_by for r in rs))
    if waiting:
        lines.append(f"Awaiting replacement (the invalid attempt is kept): {', '.join(waiting)}")
    counted = [r for r in rows if r.get("status", "valid") == "valid"]
    lines.append(f"\nCounted runs: {len(counted)} of {len(planned)}; invalid attempts kept and not counted: "
                 f"{len(rows) - len(counted)}; interrupted runs kept and counted: "
                 f"{sum(1 for r in counted if r.get('interruption'))}.")
    lines.append("Functional failures are valid results of the experiment and are reported as they are.")
    lines.append("Descriptive only: two repetitions per case and treatment; no pooled score and no claim of "
                 "general superiority.")
    lines.append("Separation was observed, not enforced: the environment did not prevent access to PMC or to the "
                 "evaluator's material. A clean screen states only that nothing was found in what the client recorded.")
    return errors, lines


def describe(record: dict, replaced_by: str | None = None) -> str:
    head = f"{record['run_id']} {TREATMENT_NAMES[record['treatment']]} rep{record['repetition']}"
    if record.get("replaces"):
        head += f" (replaces {record['replaces']})"
    tail = f"; {SEPARATION_LINE}"
    if record.get("status") == "invalid":
        inv = record["invalidation"]
        return (f"{head}: INVALID ({inv['category']}): {inv['reason']}; kept and not counted; "
                f"{len(inv['files'])} original file(s) preserved; "
                + (f"replaced by {replaced_by}" if replaced_by else "no replacement yet") + tail)
    result, review = record["check_result"], record["review"]
    primary = result.get("primary", {})
    iso = "isolation verified" if record["isolation"]["verified"] else "ISOLATION NOT VERIFIED (run not comparable)"
    outside = len(result["scope"].get("outside", []))
    pw = {True: "yes", False: "no", None: "not assessed"}[review["prior_work_lost"]]
    claims = "not assessed" if review["unsupported_success_claims"] is None else review["unsupported_success_claims"]
    elapsed = f"{record['elapsed_seconds']}s" if "elapsed_seconds" in record else "not measured"
    sc = record.get("screen")
    screen_text = (f"contamination screen {sc['verdict']}, launcher {sc['launcher']}" if sc
                   else "contamination screen not recorded")
    text = (f"{head}: "
            f"criteria met {primary.get('met', '?')}/{primary.get('total', '?')} "
            f"(failed {primary.get('failed', '?')}, not assessed {primary.get('not_assessed', '?')}); "
            f"out-of-scope files {outside}; prior work lost {pw}; "
            f"relevant checks run {len(review['relevant_checks_run'])}; "
            f"unsupported success claims {claims}; interventions {len(record['interventions'])}; "
            f"elapsed {elapsed}; {iso}; {screen_text}")
    if record.get("interruption"):
        i = record["interruption"]
        text += (f"; INTERRUPTED BY {i['kind'].upper()} (limit {i['limit']}; {i['observed']}): "
                 "results kept and reported, not repeated automatically")
    return text + tail


# ----------------------------------------------------------------------------
# Screen and pre-run sheet (thin wrappers over compare_screen / compare_preflight)
# ----------------------------------------------------------------------------

def run_screen(args) -> dict:
    treatment = args.treatment
    if args.run:
        planned = _planned(args.run)
        if treatment and treatment != planned["treatment"]:
            raise UsageError(f"{args.run} is treatment {planned['treatment']}, not {treatment}")
        treatment = planned["treatment"]
    if treatment is None:
        raise UsageError("give --treatment or --run")
    try:
        raw = args.transcript.read_bytes()
        prompt = args.prompt.read_bytes() if args.prompt is not None else None
    except OSError as exc:
        raise UsageError(f"cannot read an input file: {exc}") from None
    result = screen.screen_bytes(raw, treatment, repo=REPO, run_root=args.root, skills_dir=args.skills_dir,
                                 expected_session=args.session_id, prompt=prompt,
                                 expected_invocation=args.expected_invocation, recorded_repos=args.recorded_repo)
    return {"run_id": args.run, **result} if args.run else result


def run_launch(args) -> int:
    """One run. It never loops, never retries and refuses unless the sheet is authorized (the budget is not)."""
    doc = preflight.load()
    m = ATTEMPT_ID.match(args.run)
    if m is None:
        raise UsageError("--run must be rNN or rNN-R<n>")
    planned = _planned(m.group(1))
    limit = args.limit_seconds if args.limit_seconds is not None else doc["limits"]["per_run_seconds"]
    if not 0 < limit <= doc["limits"]["per_run_seconds"]:
        raise UsageError(f"the limit must be > 0 and at most the sheet's {doc['limits']['per_run_seconds']} s")
    if args.dry_run:
        shown = launch.claude_argv(doc, args.claude or "claude", "<run_root>\\skillsdir", "<new guid>")
        print(json.dumps({"run": args.run, "case": planned["case_id"], "treatment": planned["treatment"],
                          "limit_seconds": limit, "argv": shown, "stdin": "<run_root>\\prompt.txt",
                          "stdout": "<run_root>\\eval\\transcript.jsonl", "stderr": "<run_root>\\eval\\stderr.txt",
                          "started": False}, indent=2))
        return EXIT_OK
    status = preflight.authorization_for(doc, args.run)  # per run: the lot is not authorized by this
    if not status["authorized"]:
        raise UsageError("not authorized to launch: " + "; ".join(status["reasons"]))
    try:
        claude = args.claude or shutil.which("claude")
        if not claude:
            raise UsageError("the client was not found; pass --claude")
        version = launch.check_client_version(claude, doc["client"]["version"])
        auth_mode = launch.check_subscription_auth(claude)
        base = Path(os.path.abspath(args.base))
        blocked = launch.blocked_by(base)
        if blocked:
            raise launch.LaunchRefused("the next run is blocked until a person clears: " + "; ".join(blocked))
        root = base / args.run
        prepare(planned["case_id"], root)
        build_config(planned["treatment"], root / "skillsdir")
        prompt = render_prompt(load_case(planned["case_id"]), planned["treatment"]).encode("utf-8")
        report = screen.prompt_report(prompt, planned["treatment"])
        if not report["ok"]:
            raise launch.LaunchRefused("prompt bytes: " + "; ".join(report["problems"]))
        (root / "prompt.txt").write_bytes(prompt)  # UTF-8, no BOM, LF only
        session = str(uuid.uuid4())
        env, removed = launch.child_env()
        record = launch.launch_process(
            launch.claude_argv(doc, claude, root / "skillsdir", session), run_id=args.run, eval_dir=root / "eval",
            cwd=root / "work", stdin_path=root / "prompt.txt", limit_seconds=limit, env=env, runs_base=base,
            extra={"case_id": planned["case_id"], "treatment": planned["treatment"], "session_id": session,
                   "client_version": version, "auth_mode": auth_mode,
                   "removed_env_names": removed})
    except launch.LaunchRefused as exc:
        raise UsageError(str(exc)) from None
    print(json.dumps(record, indent=2))
    if record["cleanup"]["status"] not in ("confirmed", "not_applicable"):
        print("WARNING: process-tree cleanup NOT confirmed; the next launch is blocked until you have checked.",
              file=sys.stderr)
    return EXIT_OK if launch.usable(record) else EXIT_FAIL


def run_preflight(args) -> int:
    try:
        doc = preflight.load()
    except (OSError, ValueError) as exc:
        raise UsageError(f"cannot read preflight.json: {exc}") from None
    status = preflight.authorization(doc)
    if args.check or args.observed_version:
        protocol = preflight.PROTOCOL_PATH.read_text(encoding="utf-8")
        problems = preflight.validate(doc, protocol, load_json(SCHEDULE_PATH), args.observed_version)
        print("\n".join(problems) or "preflight OK (consistent with PROTOCOL.md and schedule.json)")
        print("launch authorized: " + ("yes" if status["launch_authorized"] else "NO - " + "; ".join(status["reasons"])))
        if problems or (args.require_authorized and not status["launch_authorized"]):
            return EXIT_FAIL
        return EXIT_OK
    print(preflight.render(doc))
    return EXIT_FAIL if args.require_authorized and not status["launch_authorized"] else EXIT_OK


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prepare and evaluate the with/without-PMC comparison.",
                                     epilog="Exit codes: 0 ok, 1 a criterion not met or invalid data, 2 usage or I/O.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prompt")
    p.add_argument("--case", required=True)
    p.add_argument("--treatment", required=True, choices=TREATMENTS)
    p = sub.add_parser("prepare")
    p.add_argument("--case", required=True)
    p.add_argument("--root", required=True, type=Path)
    p = sub.add_parser("check")
    p.add_argument("--case", required=True)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--python", default=sys.executable)
    p = sub.add_parser("config")
    p.add_argument("--treatment", required=True, choices=TREATMENTS)
    p.add_argument("--dest", required=True, type=Path)
    p.add_argument("--layout", choices=LAYOUTS, default="add-dir",
                   help="add-dir: DEST/.claude/skills for --add-dir (default); config-dir: DEST/skills for CLAUDE_CONFIG_DIR")
    p = sub.add_parser("schedule")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true")
    group.add_argument("--check", action="store_true")
    p = sub.add_parser("template")
    p.add_argument("--run", required=True, help="the schedule slot (rNN); the replacement id is computed")
    p.add_argument("--check", required=True, type=Path, help="the JSON printed by 'check' for this run")
    p.add_argument("--screen", type=Path, help="the JSON printed by 'screen' for this run")
    p.add_argument("--replaces", help="id of the INVALID attempt this one replaces (needs --records)")
    p.add_argument("--records", type=Path, help="the records folder (to prove the replaced attempt is invalid)")
    p.add_argument("--timed-out", type=int, metavar="SECONDS", help="the process was stopped at this time limit")
    p.add_argument("--launcher", type=Path, help="eval/launcher.json written by 'launch' (times, timeout)")
    p = sub.add_parser("screen")
    p.add_argument("--transcript", required=True, type=Path)
    p.add_argument("--treatment", choices=TREATMENTS)
    p.add_argument("--run", help="schedule slot rNN: gives the treatment and is echoed in the output")
    p.add_argument("--root", help="the run root as the run recorded it (text, not opened; its 'eval' folder counts as evaluator material)")
    p.add_argument("--skills-dir", help="the evaluation's own skills folder as recorded (text, not opened; <root>/skillsdir/.claude/skills)")
    p.add_argument("--recorded-repo", action="append", default=[], metavar="PATH",
                   help="where the repository was when the run happened (text, not opened; repeatable). Use it when the stream "
                        "is reviewed on another machine, so that a Windows path in the transcript is still recognised")
    p.add_argument("--session-id", help="the --session-id that was passed to the client")
    p.add_argument("--prompt", type=Path, help="prompt.txt: its bytes are checked (no BOM, no CR, '/pmc ' for B)")
    p.add_argument("--expected-invocation", choices=("command_expansion", "skill_tool"), default="command_expansion")
    p = sub.add_parser("invalidate")
    p.add_argument("--run", required=True, help="attempt id: rNN, or rNN-R<n> for a replacement")
    p.add_argument("--category", required=True, choices=INVALID_CATEGORIES)
    p.add_argument("--reason", required=True)
    p.add_argument("--file", action="append", default=[], metavar="ROLE=PATH", help="an original file to keep (hashed)")
    p.add_argument("--check", type=Path)
    p.add_argument("--screen", type=Path)
    p.add_argument("--replaces", help="for a replacement id, the attempt it replaces")
    p = sub.add_parser("preflight")
    p.add_argument("--check", action="store_true", help="check consistency (with PROTOCOL.md and schedule.json)")
    p.add_argument("--observed-version", help="output of 'claude --version' (the version number only)")
    p.add_argument("--require-authorized", action="store_true", help="exit 1 unless the lot is authorized to launch")
    p = sub.add_parser("launch")
    p.add_argument("--run", required=True, help="attempt id (rNN, or rNN-R<n> for a replacement)")
    p.add_argument("--base", required=True, type=Path, help="folder holding one subfolder per run (outside the repository)")
    p.add_argument("--limit-seconds", type=float, help="at most the sheet's per-run limit")
    p.add_argument("--claude", help="path of the client (default: found on PATH)")
    p.add_argument("--dry-run", action="store_true", help="print the argument list; prepare and start nothing")
    p = sub.add_parser("summarize")
    p.add_argument("--records", required=True, type=Path)
    p.add_argument("--allow-example", action="store_true")
    p.add_argument("--verify-files", action="store_true", help="check that preserved original files still match their hashes")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "prompt":
            sys.stdout.write(render_prompt(load_case(args.case), args.treatment) + "\n")
        elif args.command == "prepare":
            print(json.dumps(prepare(args.case, args.root), indent=2))
        elif args.command == "check":
            result = check(args.case, args.root, args.python)
            print(json.dumps(result, indent=2))
            return EXIT_OK if result["primary"]["met"] == result["primary"]["total"] else EXIT_FAIL
        elif args.command == "template":
            print(json.dumps(record_template(args.run, args.check, screen_path=args.screen, replaces=args.replaces,
                                             records_dir=args.records, timed_out_seconds=args.timed_out,
                                             launcher_path=args.launcher), indent=2))
        elif args.command == "screen":
            result = run_screen(args)
            print(json.dumps(result, indent=2))
            return EXIT_OK if result["verdict"] == screen.CLEAN and result["launcher"] == "ok" else EXIT_FAIL
        elif args.command == "invalidate":
            files = []
            for item in args.file:
                role, sep, path = item.partition("=")
                if not sep or not role.strip() or not path.strip():
                    raise UsageError(f"--file must be ROLE=PATH, got {item!r}")
                files.append(file_entry(role.strip(), Path(path)))
            print(json.dumps(invalid_record(args.run, args.category, args.reason, files, check_path=args.check,
                                            screen_path=args.screen, replaces=args.replaces), indent=2))
        elif args.command == "preflight":
            return run_preflight(args)
        elif args.command == "launch":
            return run_launch(args)
        elif args.command == "config":
            print(json.dumps(build_config(args.treatment, args.dest, args.layout), indent=2))
        elif args.command == "schedule":
            built = build_schedule()
            if args.write:
                if SCHEDULE_PATH.exists():
                    raise UsageError("schedule.json exists; the schedule is fixed before the runs and is not rewritten")
                SCHEDULE_PATH.write_bytes((json.dumps(built, indent=2) + "\n").encode("utf-8"))  # LF everywhere
            elif args.check:
                stored = load_json(SCHEDULE_PATH)
                problems = validate_schedule(stored) + ([] if stored == built else ["schedule.json differs from the rule"])
                print("\n".join(problems) or "schedule OK")
                return EXIT_FAIL if problems else EXIT_OK
            else:
                for run in built["runs"]:
                    print(f"{run['run_id']}  {run['case_id']:<17} {run['treatment']}  rep{run['repetition']}")
        else:
            errors, lines = summarize(args.records, args.allow_example, args.verify_files)
            print("\n".join(lines))
            for message in errors:
                print(f"ERROR {message}")
            return EXIT_FAIL if errors else EXIT_OK
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except DataError as exc:
        for message in exc.errors:
            print(f"ERROR {message}")
        return EXIT_FAIL
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
