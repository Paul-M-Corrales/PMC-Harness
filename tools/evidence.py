#!/usr/bin/env python3
"""Local evidence for one PMC run: a small, reviewable record kept under .handoff/.

This tool never runs the commands it records. The agent runs a check itself, then
records what it ran and what it observed. The tool only:
  * creates a new, unique folder  <root>/.handoff/evidence/<topic>-<id>/  (never
    overwriting an earlier run), after the same link preflight, local-exclude
    preparation and ``git check-ignore`` verification that the handoff skill uses;
  * records the environment, and the SHA-256 of the files of the skills actually
    installed (read through the doctor's path pre-inspection);
  * enforces rules the text alone cannot: a check is ``pass`` only when it was
    executed and its criterion was met, selected outputs are stored with their
    hash, an earlier result never counts as a final one, and a record whose
    criteria are neither met nor declared unverified is reported as invalid;
  * refuses text that looks like a secret (heuristic).

What it validates, and what it cannot: it checks fields and internal coherence (the
required fields of each status, identifiers, time zones, hashes of stored extracts,
which criteria have a passing final check). It CANNOT check that the agent really ran
a command, that the recorded exit code or output are the real ones, or that what was
observed satisfies the criterion in substance. Those remain the agent's statements,
and a reviewer must judge them.

Paths: before listing, reading or writing ``outputs/`` the whole chain
(.handoff, evidence, the run folder, outputs) must be ordinary directories, not
symbolic links or junctions. An ``--output-file`` and the local exclude file chosen
by Git are checked along every ancestor, not only the last component. A link
anywhere on those paths is rejected, so a file reached through a linked parent must
be given by its real path.

Commands (every command prints one JSON object on stdout):
  init       create the run folder and the first record
  add-check  record one check (optionally with a selected output excerpt)
  note       record an observation, historical datum, unverified aspect, pending
             item, decision, produced/modified file or a partial-evidence reason
  finish     close the record: end time, review, cycles used, and summary
  check      validate a record (reads only; changes nothing)

Exit codes: 0 done (init: complete), 1 done but partial/invalid/refused (init: the
folder exists but is not verified as ignored; check: the record has problems;
add-check/note: the input was refused and nothing was written), 2 could not be
done (arguments, missing dependency, a failed preflight, nothing created).

Limits, stated plainly:
  * The record is not authenticated and not tamper-proof: anyone with write access
    can edit it. Hashes help to notice accidental changes, nothing more.
  * Nothing here makes a run reproducible. It records what was observed.
  * The secret scan is a heuristic over a few well-known shapes. Finding nothing is
    NOT a guarantee that nothing sensitive is present; the agent must still review
    and redact what it stores. Evidence that was redacted or had parts omitted must
    be declared partial (``note --kind partial``).
  * Link checks are point-in-time checks, not isolation against a file system that
    changes concurrently.
  * It needs PyYAML through validate_skills.py (shared with the doctor); without it
    it stops with exit 2 and never installs anything.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import stat as stat_module
import subprocess
import sys
import tempfile
from pathlib import Path

import doctor

vs = doctor.vs

SCHEMA_VERSION = 1
EXIT_OK, EXIT_PARTIAL, EXIT_FAILED = 0, 1, 2
STATUSES = ("pass", "fail", "blocked", "not_run", "not_applicable")
PHASES = ("final", "earlier")
NOTE_KINDS = ("observation", "historical", "unverified", "pending", "decision", "file_created", "file_modified",
              "partial")
EXCLUDE_LINE = "/.handoff/"
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
TOPIC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
CHECK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,40}$")
MAX_TEXT = 4000
MAX_OUTPUT_BYTES = 64 * 1024
MAX_CHECKS = 500
LIMITS_TEXT = ("Not authenticated and not tamper-proof; does not make the run reproducible; "
               "records what the agent says it ran and observed.")

SECRET_PATTERNS = (
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("API key shape (sk-...)", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.")),
    ("bearer authorization", re.compile(r"(?i)authorization:\s*bearer\s+\S+")),
    ("credential assignment", re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\b\s*[:=]\s*\S+")),
)
ENV_LINE_RE = re.compile(r"^[A-Z_][A-Z0-9_]*=", re.MULTILINE)


class Refused(Exception):
    """An input was refused; nothing was written."""

    def __init__(self, message: str, code: int = EXIT_PARTIAL):
        super().__init__(message)
        self.code = code


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------

def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def parse_time(value) -> bool:
    """True if value is an ISO 8601 timestamp that carries a time zone."""
    if not isinstance(value, str):
        return False
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def valid_topic(topic: str) -> str | None:
    """Same rule as the handoff skill's topic. Returns an error message or None."""
    if not TOPIC_RE.match(topic or ""):
        return ("topic must be 1-64 characters: letters, digits, '-' or '_', starting with a letter or digit "
                "(no '/', '\\', '.', spaces or '..')")
    if topic.lower() in RESERVED:
        return "topic is a reserved Windows device name"
    return None


def scan_secrets(texts: dict[str, str]) -> list[str]:
    """Names of heuristic secret shapes found, as 'field: shape'. Never returns matched text."""
    flags: list[str] = []
    for field, text in texts.items():
        if not isinstance(text, str):
            continue
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                flags.append(f"{field}: {label}")
        if len(ENV_LINE_RE.findall(text)) >= 8:
            flags.append(f"{field}: looks like an environment variable dump")
    return flags


def check_texts(**fields) -> None:
    for name, value in fields.items():
        if name != "output" and isinstance(value, str) and len(value) > MAX_TEXT:  # outputs have their own cap
            raise Refused(f"{name} is longer than {MAX_TEXT} characters; store a selected excerpt instead")
    flags = scan_secrets({k: v for k, v in fields.items() if isinstance(v, str)})
    if flags:
        raise Refused("refused, nothing was written: text that looks sensitive in " + "; ".join(flags) +
                      ". Redact or omit it, record that with `note --kind partial`, and try again. "
                      "This scan is a heuristic: passing it proves nothing.")


def require_dependency() -> None:
    if vs is None:
        raise Refused("PyYAML or validate_skills.py cannot be imported, so links cannot be checked "
                      f"({doctor.VALIDATOR_ERROR}). Install PyYAML yourself; this tool never installs it.", EXIT_FAILED)


def git(root: Path, *args: str):
    """Read-only Git, each argument separate, no shell. Returns (code, stdout) or (None, reason)."""
    command = ["git", "--no-pager", "--no-optional-locks", "-c", "core.fsmonitor=false", *args]
    try:
        done = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=30, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"{exc.__class__.__name__}"
    return done.returncode, done.stdout.strip()


def component_problem(path: Path, want_directory: bool, root: Path) -> str | None:
    if not os.path.lexists(path):
        return None
    try:
        shown = os.path.relpath(path, root) if path != root else "(root)"
    except ValueError:  # another drive
        shown = str(path)
    if vs.is_link(path):
        return f"{shown} is a symbolic link or junction"
    mode = os.lstat(path).st_mode
    if want_directory and not stat_module.S_ISDIR(mode):
        return f"{shown} exists and is not a directory"
    if not want_directory and not stat_module.S_ISREG(mode):
        return f"{shown} exists and is not an ordinary file"
    return None


def ancestor_link_problem(path: Path) -> str | None:
    """lstat only: the first symbolic link or junction among the path and every ancestor up to the anchor."""
    absolute = Path(os.path.abspath(path))
    for candidate in (*reversed(absolute.parents), absolute):  # from the anchor down to the path
        if os.path.lexists(candidate) and vs.is_link(candidate):
            return f"{candidate} is a symbolic link or junction"
    return None


def outputs_problem(run: Path) -> str | None:
    """outputs/ may be listed, read or written only if .handoff, evidence, the run and outputs are ordinary directories."""
    outputs = run / "outputs"
    if not os.path.lexists(outputs):
        return None
    for path in (run.parent.parent, run.parent, run, outputs):
        problem = component_problem(path, True, run.parent.parent.parent)
        if problem:
            return problem
    return None


def nearest_existing_problem(path: Path, root: Path) -> str | None:
    probe = path
    while not os.path.lexists(probe):
        probe = probe.parent
    return component_problem(probe, True, root) if probe != path else None


def write_json_atomically(path: Path, data: dict) -> None:
    """Replace ``path`` with ``data`` through a new, exclusively created temporary file in its folder."""
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def open_run(directory: str) -> tuple[Path, dict]:
    """Validate that ``directory`` is a run folder under .handoff/evidence/ and load its record."""
    require_dependency()
    run = Path(os.path.abspath(directory))
    evidence_dir, handoff_dir = run.parent, run.parent.parent
    if evidence_dir.name != "evidence" or handoff_dir.name != ".handoff":
        raise Refused("the folder must be <root>/.handoff/evidence/<run>/", EXIT_FAILED)
    for path in (handoff_dir, evidence_dir, run):
        problem = component_problem(path, True, handoff_dir.parent)
        if problem:
            raise Refused(f"refused: {problem}", EXIT_FAILED)
    record_path = run / "evidence.json"
    problem = component_problem(record_path, False, handoff_dir.parent)
    if problem or not record_path.exists():
        raise Refused(f"refused: {problem or 'evidence.json is missing'}", EXIT_FAILED)
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"evidence.json cannot be read ({exc.__class__.__name__})", EXIT_FAILED)
    if not isinstance(record, dict):
        raise Refused("evidence.json is not a JSON object", EXIT_FAILED)
    return run, record


# ----------------------------------------------------------------------------
# Skills actually installed
# ----------------------------------------------------------------------------

def collect_skills(installed_root: str | None, names: list[str]) -> list[dict]:
    result = []
    for name in names:
        if name not in doctor.SKILLS:
            raise Refused(f"unknown skill {name!r}; the PMC skills are: {', '.join(doctor.SKILLS)}", EXIT_FAILED)
        if not installed_root:
            result.append({"name": name, "status": "unavailable", "reason": "installed root not provided"})
            continue
        root = Path(os.path.abspath(installed_root))
        presence = doctor.check_presence("installed", root, name)
        if presence["status"] != "pass":
            result.append({"name": name, "status": "unavailable", "reason": presence["reason"]})
            continue
        tree = doctor.inspect_tree(root / name)
        if tree["errors"] or tree["links"] or tree["sensitive"] or not tree["files"]:
            result.append({"name": name, "status": "unavailable",
                           "reason": "the path pre-inspection rejected or could not complete the tree",
                           "links": tree["links"], "sensitive": tree["sensitive"], "errors": tree["errors"]})
            continue
        hashed = doctor.hash_files(root / name, tree["files"])
        if hashed["errors"]:
            result.append({"name": name, "status": "unavailable", "reason": "some files could not be read",
                           "errors": hashed["errors"]})
            continue
        result.append({"name": name, "status": "hashed", "installed_root": str(root), "files": hashed["hashes"]})
    return result


# ----------------------------------------------------------------------------
# init
# ----------------------------------------------------------------------------

def cmd_init(args) -> tuple[dict, int]:
    require_dependency()
    problem = valid_topic(args.topic)
    if problem:
        raise Refused(problem, EXIT_FAILED)
    for item in args.tool or []:
        if "=" not in item or not item.split("=", 1)[0].strip():
            raise Refused("--tool must be NAME=VERSION", EXIT_FAILED)
    # Every user-provided text that is persisted goes through the same heuristic, before anything is written.
    check_texts(objective=args.objective, authorization=args.authorization or "", client=args.client or "",
                client_version=args.client_version or "", model=args.model or "",
                installed_root=args.installed_root or "",
                **{f"criterion{i + 1}": text for i, text in enumerate(args.criterion or [])},
                **{f"tool{i + 1}": item for i, item in enumerate(args.tool or [])})
    root = Path(os.path.abspath(args.root))
    if not root.is_dir() or vs.is_link(root):
        raise Refused("the root is not an ordinary directory", EXIT_FAILED)
    code, top = git(root, "rev-parse", "--show-toplevel")
    if code != 0:
        raise Refused("the root is not inside a Git repository (or Git is not available); nothing was written",
                      EXIT_FAILED)
    try:
        same = os.path.samefile(top, root)
    except OSError:
        same = False
    if not same:
        raise Refused("the root is not the repository root; nothing was written", EXIT_FAILED)
    code, branch = git(root, "branch", "--show-current")
    branch = branch if code == 0 and branch else "detached HEAD"
    code, head = git(root, "rev-parse", "--verify", "HEAD")
    head = head if code == 0 and head else "no commits yet"
    git_version = git(root, "--version")[1] or "unknown"
    code, exclude_rel = git(root, "rev-parse", "--git-path", "info/exclude")
    if code != 0 or not exclude_rel:
        raise Refused("could not locate the local exclude file; nothing was written", EXIT_FAILED)
    exclude = Path(os.path.abspath(os.path.join(root, exclude_rel)))

    # Preflight: every destination component, before anything is written.
    problems = [ancestor_link_problem(root), ancestor_link_problem(exclude)]
    for path in (root, root / ".handoff", root / ".handoff" / "evidence"):
        problems.append(component_problem(path, True, root))
    problems.append(nearest_existing_problem(root / ".handoff" / "evidence", root))
    problems.append(component_problem(exclude.parent, True, root))
    problems.append(component_problem(exclude, False, root))
    problems.append(nearest_existing_problem(exclude.parent, root))
    problems = [p for p in problems if p]
    if problems:
        raise Refused("preflight failed, nothing was written: " + "; ".join(problems), EXIT_FAILED)

    skills = collect_skills(args.installed_root, args.skill or [])

    # Prepare the local exclude first, as handoff does; if it fails, write nothing else.
    try:
        exclude_state = ensure_exclude(exclude)
    except OSError as exc:
        raise Refused(f"the local exclude file could not be prepared ({exc.__class__.__name__}); "
                      "nothing else was written", EXIT_FAILED)

    evidence_dir = root / ".handoff" / "evidence"
    run = None
    try:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        for _ in range(8):
            run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(2)
            candidate = evidence_dir / f"{args.topic}-{run_id}"
            try:
                os.mkdir(candidate)  # exclusive: fails if the name exists
            except FileExistsError:
                continue
            run, identifier = candidate, f"{args.topic}-{run_id}"
            break
        if run is None:
            raise Refused("could not find an unused run name; nothing was recorded and no earlier run was touched",
                          EXIT_FAILED)
        record = {
            "schema_version": SCHEMA_VERSION,
            "evidence_id": identifier,
            "topic": args.topic,
            "started_at": now(),
            "ended_at": None,
            "authorization": args.authorization or "not recorded",
            "objective": args.objective,
            "acceptance_criteria": [{"id": f"AC{i + 1}", "text": text} for i, text in enumerate(args.criterion or [])],
            "environment": {
                "cwd": os.getcwd(), "root": str(root), "branch": branch, "head": head,
                "client": args.client or "unknown", "client_version": args.client_version or "unknown",
                "model": args.model or "unknown",
                "tools": {"python": sys.version.split()[0], "git": git_version,
                          **dict(item.split("=", 1) for item in (args.tool or []) if "=" in item)},
            },
            "skills": skills,
            "checks": [],
            "files": {"created": [], "modified": []},
            "observations": [], "historical": [], "unverified": [], "pending": [], "decisions": [],
            "review": {"kind": "none", "note": ""},
            "cycles_used": "unknown",
            "evidence_partial": False, "partial_reasons": [],
            "limits": LIMITS_TEXT,
        }
        record_path = run / "evidence.json"
        with open(record_path, "x", encoding="utf-8", newline="\n") as handle:  # exclusive create
            json.dump(record, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
    except OSError as exc:
        left = f" The folder {run} was created and left in place." if run else ""
        raise Refused(f"the evidence folder or record could not be written ({exc.__class__.__name__}).{left}",
                      EXIT_FAILED)

    relative = f".handoff/evidence/{run.name}/evidence.json"
    ignore_code, rule = git(root, "check-ignore", "-v", "--", relative)
    if ignore_code == 0:
        ignore = {"status": "ignored", "rule": rule}
    elif ignore_code == 1:
        ignore = {"status": "not_ignored", "rule": ""}
    else:
        ignore = {"status": "not_verified", "rule": ""}
    complete = ignore["status"] == "ignored"
    result = {
        "ok": True, "complete": complete, "directory": str(run), "evidence_id": run.name,
        "steps": {"exclude_line": exclude_state, "record": "written", "ignore_verification": ignore},
        "note": "" if complete else ("The folder exists but Git does not report it as ignored (or this could not be "
                                     "verified): it may show up in `git status` and could be committed by mistake. "
                                     "Nothing was deleted, moved or staged; the decision is yours."),
    }
    return result, EXIT_OK if complete else EXIT_PARTIAL


def ensure_exclude(path: Path) -> str:
    """Append '/.handoff/' to the local exclude file if missing. Append-only; never rewrites."""
    if os.path.lexists(path):
        data = path.read_bytes()
        if any(line.rstrip("\r") == EXCLUDE_LINE for line in data.decode("utf-8", errors="replace").split("\n")):
            return "already_present"
        prefix = b"" if (not data or data.endswith(b"\n")) else b"\n"
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        prefix = b""
    with open(path, "ab") as handle:
        handle.write(prefix + EXCLUDE_LINE.encode("ascii") + b"\n")
    return "added"


# ----------------------------------------------------------------------------
# add-check, note, finish
# ----------------------------------------------------------------------------

def validate_check_fields(c: dict) -> list[str]:
    """Rules for a recorded check (also used when validating a whole record)."""
    problems = []
    status = c.get("status")
    if status not in STATUSES:
        return [f"status {status!r} is not one of {', '.join(STATUSES)}"]
    if c.get("phase") not in PHASES:
        problems.append(f"phase {c.get('phase')!r} is not one of {', '.join(PHASES)}")
    has_how = bool(c.get("command")) or bool(c.get("method"))
    if status in ("pass", "fail"):
        if not has_how:
            problems.append(f"{status} needs a command or a method that was actually used")
        if c.get("command") and c.get("exit_code") is None:
            problems.append(f"{status} with a command needs the exit code")
        if not str(c.get("observed") or "").strip():
            problems.append(f"{status} needs the observed result")
        if status == "pass" and not str(c.get("expected") or "").strip():
            problems.append("pass needs the expected result it was compared with")
    else:
        if not str(c.get("reason") or "").strip():
            problems.append(f"{status} needs a reason")
    return problems


def next_output_name(run: Path, check_id: str) -> str:
    outputs = run / "outputs"
    existing = len(list(outputs.iterdir())) if outputs.is_dir() else 0
    return f"{existing + 1:02d}-{re.sub(r'[^A-Za-z0-9_.-]', '_', check_id)}.txt"


def read_output(args) -> tuple[bytes | None, str | None]:
    if args.output_text is not None:
        data = args.output_text.encode("utf-8")
    elif args.output_file:
        path = Path(os.path.abspath(args.output_file))
        ancestor = ancestor_link_problem(path)  # lstat only: nothing is stat-ed through a link, let alone read
        if ancestor:
            raise Refused(f"the output file is reached through a link ({ancestor}); it was not read")
        if vs.is_link(path) or not path.is_file():
            raise Refused("the output file must be an ordinary file (not a link)")
        if doctor._is_sensitive(path.name) or any(doctor._is_sensitive(part) for part in path.parts[-3:-1]):
            raise Refused("the output file (or its folder) has a sensitive-looking name; it was not read")
        if path.stat().st_size > MAX_OUTPUT_BYTES:
            raise Refused(f"the output is larger than {MAX_OUTPUT_BYTES} bytes; store a selected excerpt")
        data = path.read_bytes()
    else:
        return None, None
    if len(data) > MAX_OUTPUT_BYTES:
        raise Refused(f"the output is larger than {MAX_OUTPUT_BYTES} bytes; store a selected excerpt")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refused("the output is not valid UTF-8 text; it is not stored")
    return data, text


def cmd_add_check(args) -> tuple[dict, int]:
    run, record = open_run(args.dir)
    if not CHECK_ID_RE.match(args.id or ""):
        raise Refused("check id must be letters, digits, '.', '_' or '-' (max 41 characters)")
    checks = record.setdefault("checks", [])
    if len(checks) >= MAX_CHECKS:
        raise Refused(f"the record already has {MAX_CHECKS} checks")
    if any(c.get("id") == args.id for c in checks):
        raise Refused(f"a check with id {args.id!r} already exists; ids are never reused")
    if args.criterion not in {c["id"] for c in record.get("acceptance_criteria", [])}:
        raise Refused(f"unknown acceptance criterion {args.criterion!r}")
    superseded = None
    if args.supersedes:
        superseded = next((c for c in checks if c.get("id") == args.supersedes), None)
        if superseded is None:
            raise Refused(f"cannot supersede unknown check {args.supersedes!r}")
        if superseded.get("superseded_by"):
            raise Refused(f"check {args.supersedes!r} was already superseded")
        if superseded.get("criterion") != args.criterion:
            raise Refused(f"check {args.supersedes!r} belongs to criterion {superseded.get('criterion')!r}; a "
                          f"replacement must be for the same criterion, not {args.criterion!r}")
    check = {
        "id": args.id, "criterion": args.criterion, "status": args.status, "phase": args.phase,
        "command": args.command, "cwd": args.cwd, "method": args.method, "expected": args.expected,
        "observed": args.observed, "exit_code": args.exit_code, "reason": args.reason,
        "recorded_at": now(), "supersedes": args.supersedes, "superseded_by": None,
        "evidence_path": None, "output": None,
    }
    problems = validate_check_fields(check)
    if problems:
        raise Refused("refused, nothing was written: " + "; ".join(problems))
    data, text = read_output(args)
    check_texts(command=args.command, cwd=args.cwd, method=args.method, expected=args.expected,
                observed=args.observed, reason=args.reason, **({"output": text} if text is not None else {}))
    if data is not None:
        blocked = outputs_problem(run)
        if blocked:
            raise Refused(f"refused, nothing was written: {blocked}", EXIT_FAILED)
        (run / "outputs").mkdir(exist_ok=True)
        name = next_output_name(run, args.id)
        target = run / "outputs" / name
        try:
            with open(target, "xb") as handle:  # exclusive: never overwrites an earlier output
                handle.write(data)
        except FileExistsError:
            raise Refused(f"outputs/{name} already exists; an earlier output is never overwritten and nothing "
                          "was recorded", EXIT_FAILED)
        except OSError as exc:
            raise Refused(f"the output could not be stored ({exc.__class__.__name__}); nothing was recorded",
                          EXIT_FAILED)
        check["evidence_path"] = f"outputs/{name}"
        check["output"] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    if superseded is not None:
        superseded["phase"] = "earlier"
        superseded["superseded_by"] = args.id
    checks.append(check)
    write_json_atomically(run / "evidence.json", record)
    return {"ok": True, "check": args.id, "status": args.status, "phase": args.phase,
            "evidence_path": check["evidence_path"], "superseded": args.supersedes}, EXIT_OK


def cmd_note(args) -> tuple[dict, int]:
    run, record = open_run(args.dir)
    text = (args.text or "").strip()
    if not text:
        raise Refused("the text is empty")
    check_texts(text=text, source=args.source or "")
    if args.kind in ("file_created", "file_modified"):
        pure = Path(text.replace("\\", "/"))
        # Judge the text itself, not the host's idea of "absolute": '/x' has no drive on Windows.
        if text.startswith(("/", "\\")) or pure.is_absolute() or ".." in pure.parts or re.match(r"^[A-Za-z]:", text) \
                or any(doctor._is_sensitive(part) for part in pure.parts):
            raise Refused("files are recorded as relative paths inside the project, without '..' and without "
                          "sensitive-looking names")
        record["files"]["created" if args.kind == "file_created" else "modified"].append(pure.as_posix())
    elif args.kind == "historical":
        if not (args.source or "").strip():
            raise Refused("a historical datum needs --source: who reported it, and where")
        record["historical"].append({"text": text, "source": args.source, "recorded_at": now()})
    elif args.kind == "partial":
        record["evidence_partial"] = True
        record["partial_reasons"].append(text)
    else:
        key = {"observation": "observations", "unverified": "unverified", "pending": "pending",
               "decision": "decisions"}[args.kind]
        record[key].append(text)
    write_json_atomically(run / "evidence.json", record)
    return {"ok": True, "kind": args.kind}, EXIT_OK


def declares(entry: str, criterion_id) -> bool:
    """True when an 'unverified' note starts with this exact criterion id ('AC1: ...'), so 'AC10: ...' is not 'AC1'."""
    if not criterion_id:
        return False
    return re.match(rf"\s*{re.escape(str(criterion_id))}(?![A-Za-z0-9_-])", entry) is not None


def analyse(run: Path, record: dict) -> dict:
    """Validate a record and summarise it. Reads only."""
    problems: list[str] = []
    blocked_outputs = outputs_problem(run)
    if blocked_outputs:
        problems.append(f"outputs/ was not read: {blocked_outputs}")
    if record.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}")
    for key in ("evidence_id", "topic", "objective", "environment", "acceptance_criteria", "checks"):
        if key not in record:
            problems.append(f"missing field {key!r}")
    if not parse_time(record.get("started_at")):
        problems.append("started_at is not an ISO 8601 time with a time zone")
    if record.get("ended_at") is not None and not parse_time(record.get("ended_at")):
        problems.append("ended_at is not an ISO 8601 time with a time zone")
    criteria = record.get("acceptance_criteria") if isinstance(record.get("acceptance_criteria"), list) else []
    ids = [c.get("id") for c in criteria if isinstance(c, dict)]
    if len(ids) != len(set(ids)):
        problems.append("acceptance criteria ids are not unique")
    checks = record.get("checks") if isinstance(record.get("checks"), list) else []
    check_ids = [c.get("id") for c in checks if isinstance(c, dict)]
    if len(check_ids) != len(set(check_ids)):
        problems.append("check ids are not unique")
    by_id = {c.get("id"): c for c in checks if isinstance(c, dict)}
    for c in checks:
        if not isinstance(c, dict):
            problems.append("a check is not an object")
            continue
        label = f"check {c.get('id')!r}"
        problems += [f"{label}: {p}" for p in validate_check_fields(c)]
        if c.get("criterion") not in ids:
            problems.append(f"{label}: unknown criterion {c.get('criterion')!r}")
        if not parse_time(c.get("recorded_at")):
            problems.append(f"{label}: recorded_at has no valid time zone")
        if c.get("supersedes"):
            old = by_id.get(c["supersedes"])
            if old is None:
                problems.append(f"{label}: supersedes points to an unknown check")
            elif old.get("criterion") != c.get("criterion"):
                problems.append(f"{label}: supersedes a check of another criterion; a replacement must be for the "
                                "same criterion")
        if c.get("superseded_by"):
            newer = by_id.get(c["superseded_by"])
            if newer is None:
                problems.append(f"{label}: superseded_by points to an unknown check")
            elif newer.get("criterion") != c.get("criterion"):
                problems.append(f"{label}: superseded_by a check of another criterion; a replacement must be for "
                                "the same criterion")
            if c.get("phase") != "earlier":
                problems.append(f"{label}: a superseded check must be in the earlier phase")
        if c.get("evidence_path") and not blocked_outputs:
            target = run / c["evidence_path"]
            parts = Path(c["evidence_path"]).parts
            if len(parts) != 2 or parts[0] != "outputs" or ".." in parts:
                problems.append(f"{label}: evidence_path is outside outputs/")
            elif vs.is_link(target) or not target.is_file():
                problems.append(f"{label}: the output file is missing or is a link")
            else:
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                if digest != (c.get("output") or {}).get("sha256"):
                    problems.append(f"{label}: the output file no longer matches its recorded SHA-256")
    finals = [c for c in checks if isinstance(c, dict) and c.get("phase") == "final" and not c.get("superseded_by")]
    declared = [str(x) for x in record.get("unverified", [])]
    summary_rows = []
    for criterion in criteria:
        cid = criterion.get("id") if isinstance(criterion, dict) else None
        statuses = [c.get("status") for c in finals if c.get("criterion") == cid]
        if "fail" in statuses:
            state = "failed"
        elif "pass" in statuses and all(s in ("pass", "not_applicable") for s in statuses):
            state = "met"
        elif statuses and all(s == "not_applicable" for s in statuses):
            state = "not_applicable"
        else:
            state = "unverified"
        if state == "unverified" and not any(declares(entry, cid) for entry in declared):
            problems.append(f"criterion {cid} has no passing final check and is not declared unverified")
        summary_rows.append({"criterion": cid, "state": state, "final_checks": statuses})
    states = [row["state"] for row in summary_rows]
    if not criteria:
        outcome = "no_criteria"
    elif "failed" in states:
        outcome = "failed"
    elif all(s == "met" for s in states):  # not_applicable is not a met criterion: it leaves the outcome partial
        outcome = "all_criteria_met"
    else:
        outcome = "partial"
    return {
        "valid": not problems, "problems": problems, "outcome": outcome, "criteria": summary_rows,
        "evidence_partial": bool(record.get("evidence_partial")),
        "stale_earlier_checks": [c.get("id") for c in checks if isinstance(c, dict) and c.get("phase") == "earlier"],
        "finished": record.get("ended_at") is not None,
    }


def cmd_finish(args) -> tuple[dict, int]:
    run, record = open_run(args.dir)
    blocked = outputs_problem(run)
    if blocked:
        raise Refused(f"refused before reading any extract: {blocked}", EXIT_FAILED)
    if args.cycles_used != "unknown" and not (args.cycles_used.isdigit()):
        raise Refused("--cycles-used must be a non-negative integer or 'unknown'")
    check_texts(review_note=args.review_note or "")
    record["ended_at"] = now()
    record["review"] = {"kind": args.review, "note": args.review_note or ""}
    record["cycles_used"] = "unknown" if args.cycles_used == "unknown" else int(args.cycles_used)
    report = analyse(run, record)
    record["summary"] = {"outcome": report["outcome"], "criteria": report["criteria"],
                         "valid_when_closed": report["valid"]}
    write_json_atomically(run / "evidence.json", record)
    return {"ok": True, **report}, EXIT_OK if report["valid"] else EXIT_PARTIAL


def cmd_check(args) -> tuple[dict, int]:
    run, record = open_run(args.dir)
    blocked = outputs_problem(run)
    if blocked:
        raise Refused(f"refused before reading any extract: {blocked}", EXIT_FAILED)
    report = analyse(run, record)
    return {"ok": True, **report}, EXIT_OK if report["valid"] else EXIT_PARTIAL


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Local evidence for one PMC run. Never runs the commands it records.")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    init = sub.add_parser("init", help="create <root>/.handoff/evidence/<topic>-<id>/ and the first record")
    init.add_argument("--root", required=True, help="the repository root")
    init.add_argument("--topic", required=True, help="handoff-style topic: letters, digits, '-' and '_'")
    init.add_argument("--objective", required=True)
    init.add_argument("--criterion", action="append", help="an acceptance criterion (repeatable; ids AC1, AC2...)")
    init.add_argument("--authorization", help="short note of what the user authorized (no quotes of secrets)")
    init.add_argument("--installed-root", help="the skills folder that was actually used (for skill hashes)")
    init.add_argument("--skill", action="append", help="a PMC skill that was actually loaded (repeatable)")
    init.add_argument("--client")
    init.add_argument("--client-version")
    init.add_argument("--model")
    init.add_argument("--tool", action="append", help="NAME=VERSION of a tool in use (repeatable)")

    add = sub.add_parser("add-check", help="record one check that the agent ran itself")
    add.add_argument("--dir", required=True)
    add.add_argument("--id", required=True)
    add.add_argument("--criterion", required=True, help="an acceptance criterion id such as AC1")
    add.add_argument("--status", required=True, choices=STATUSES)
    add.add_argument("--phase", choices=PHASES, default="final",
                     help="final = the state being delivered; earlier = before a later relevant change")
    add.add_argument("--command", help="the command as it was run (recorded, never executed)")
    add.add_argument("--cwd", help="the directory it was run in")
    add.add_argument("--method", help="how it was checked when there is no command (for example 'read and compared')")
    add.add_argument("--expected")
    add.add_argument("--observed")
    add.add_argument("--exit-code", type=int)
    add.add_argument("--reason", help="required for blocked, not_run and not_applicable")
    add.add_argument("--output-file", help="a file with a SELECTED, reviewed excerpt to store")
    add.add_argument("--output-text", help="a short selected, reviewed excerpt to store")
    add.add_argument("--supersedes", help="id of an earlier check this one replaces (it becomes 'earlier')")

    note = sub.add_parser("note", help="record a note")
    note.add_argument("--dir", required=True)
    note.add_argument("--kind", required=True, choices=NOTE_KINDS)
    note.add_argument("--text", required=True)
    note.add_argument("--source", help="required for historical data: who reported it, and where")

    finish = sub.add_parser("finish", help="close the record and summarise it")
    finish.add_argument("--dir", required=True)
    finish.add_argument("--review", choices=("none", "self", "separate"), default="none")
    finish.add_argument("--review-note")
    finish.add_argument("--cycles-used", default="unknown", help="a non-negative integer, or 'unknown' (the default)")

    check = sub.add_parser("check", help="validate a record (reads only)")
    check.add_argument("--dir", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)  # argparse exits with 2 on invalid arguments
    handlers = {"init": cmd_init, "add-check": cmd_add_check, "note": cmd_note, "finish": cmd_finish,
                "check": cmd_check}
    try:
        result, code = handlers[args.subcommand](args)
    except Refused as refusal:
        result, code = {"ok": False, "error": str(refusal)}, refusal.code
    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=True) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
