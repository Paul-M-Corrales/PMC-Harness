#!/usr/bin/env python3
"""Run-state record: tasks, a content baseline per declared file, and a reconciliation query.

This tool keeps one JSON file per run (an explicit path given by the caller) that lists tasks, the
files each task was given, and what the coordinator DECLARES about them. It organizes and checks that
bookkeeping. It does not:

* supervise, detect or restart anything (no PID, watchdog, hook or client event);
* reassign tasks or touch the files of the work (it only reads the declared paths);
* run processes, commands, models, checks or network calls;
* prove that an executor is active, progressing or finished: every state is a declaration;
* prove that a check or inspection was really carried out: a reference is recorded text;
* judge whether a changed file is correct, defective or partial: it compares content and reports.

"Reconciliation complete" does not mean "mission accepted". Functional criteria and acceptance are
outside this tool.

Commands (every one needs an explicit --record path; only the ones marked [writes] modify it):
  init                  [writes] create a new record; needs --root and --persist, never overwrites
  add-task              [writes] add a pending task with its files (relative to the record's root)
  launch                [writes] pending -> launched; captures an immutable baseline for each file
  transition            [writes] end_reported | unknown | blocked | pending (a note is required)
  confirm-end           [writes] declare, with a method and a reference, that the executor ended
  reconcile             [writes] declare the inspection of every file of a launched task
  compare                        read-only: baseline vs current content of one task's files
  reconciliation-status          read-only: what is reconciled, current, pending, blocked or unknown
  validate                       read-only: check the record against the schema and the transition table

Exit codes: 0 done (for reconciliation-status: all launched tasks reconciled and current);
1 refused or incomplete (nothing was written by a refused command); 2 usage or I/O problem.

Single writer by design: there is no lock, and a concurrent writer can win a race. The path checks
(links, root, record) are made at one moment; a file system that changes concurrently can defeat them.
Standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import secrets
import stat as stat_module
import sys
import tempfile
from pathlib import Path, PurePosixPath

SCHEMA_VERSION = 1
EXIT_OK, EXIT_REFUSED, EXIT_PROBLEM = 0, 1, 2
MAX_FILE_BYTES = 16 * 1024 * 1024
BLOCK = 1024 * 1024
MAX_TEXT = 500
MAX_TASKS = 500
MAX_FILES_PER_TASK = 200
MAX_RECORD_BYTES = 8 * 1024 * 1024

STATES = ("pending", "launched", "end_reported", "unknown", "reconciled", "blocked")
# Explicit table. Guards that need more than the state are in the functions that apply them.
TRANSITIONS = {
    "pending": ("launched", "blocked"),
    "launched": ("end_reported", "unknown", "blocked"),
    "end_reported": ("unknown", "blocked", "reconciled"),
    "unknown": ("end_reported", "blocked"),
    # Unblocking: pending only if never launched; unknown only if launched with no end declared;
    # end_reported only if launched with an end declared.
    "blocked": ("pending", "unknown", "end_reported"),
    "reconciled": ("reconciled",),      # a new reconciliation replaces the current one; history is kept
}
TRANSITION_TARGETS_BY_COMMAND = ("end_reported", "unknown", "blocked", "pending")
COMPARISONS = ("unchanged", "modified", "created", "deleted", "not_inspected")
DECLARED = ("unchanged", "changed")  # what the coordinator says about a file after inspecting it
DECLARED_FOR = {"unchanged": ("unchanged",), "modified": ("changed",), "created": ("changed",),
                "deleted": ("changed",)}

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}

# Sensitive names: the union of tools/doctor.py (SENSITIVE_PATTERNS) and the filter in
# skills/review-changes/references/git-commands.md. Repeated here on purpose: importing doctor would
# pull in PyYAML. tests/test_runstate.py checks that doctor's patterns are covered.
SENSITIVE_PATTERNS = (
    ".env", ".env.*", ".npmrc", ".pypirc", ".netrc", ".git-credentials", "kubeconfig", "terraform.tfstate",
    "terraform.tfstate.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.ppk", "*.kdbx", "*.tfvars",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "service-account*", "*secret*", "*credential*",
    "*private_key*", "*private-key*", ".ssh", ".aws", ".gnupg",
)
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."),
    re.compile(r"(?i)authorization:\s*bearer\s+\S+"),
    re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\b\s*[:=]\s*\S+"),
)
LIMITS_TEXT = ("Every state, end confirmation, inspection and reference is a declaration by the coordinator, not a "
               "verified fact. The tool compares file content with a baseline; it does not decide whether a "
               "changed file is correct, defective or partial. Not authenticated and not tamper-proof.")
NOT_ACCEPTANCE = "Reconciliation complete does not mean mission accepted."

_LINK_REPARSE_TAGS = (0xA000000C, 0xA0000003)  # symbolic link, mount point (junction)


class Refused(Exception):
    """A request was refused; nothing was written."""

    def __init__(self, message: str, code: int = EXIT_REFUSED):
        super().__init__(message)
        self.code = code


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------

def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def parse_time(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def is_link(path) -> bool:
    """Symbolic link or Windows junction, by lstat. Other reparse points (cloud placeholders) are ordinary."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat_module.S_ISLNK(info.st_mode):
        return True
    tag = getattr(info, "st_reparse_tag", None)
    return tag is not None and tag in _LINK_REPARSE_TAGS


def link_in_chain(path: Path) -> str | None:
    """First link among the path and every ancestor (lstat only), or None."""
    absolute = Path(os.path.abspath(path))
    for candidate in (*reversed(absolute.parents), absolute):
        if os.path.lexists(candidate) and is_link(candidate):
            return str(candidate)
    return None


def check_text(name: str, value, *, required: bool = True) -> str:
    if not isinstance(value, str) or (required and not value.strip()):
        raise Refused(f"{name} must be a non-empty text")
    if len(value) > MAX_TEXT:
        raise Refused(f"{name} is longer than {MAX_TEXT} characters; record a short reference instead")
    if any(ord(ch) < 32 and ch not in "\t" for ch in value):
        raise Refused(f"{name} contains control characters")
    for pattern in SECRET_PATTERNS:
        if pattern.search(value):
            raise Refused(f"{name} looks like it contains a secret; nothing was written. Name the file or "
                          "location instead of the value (this scan is a heuristic and proves nothing)")
    return value.strip()


def check_id(value: str) -> str:
    if not isinstance(value, str) or not ID_RE.match(value):
        raise Refused("task id must be 1-40 characters: letters, digits, '.', '_' or '-', starting with a "
                      "letter or digit")
    if value.lower() in RESERVED:
        raise Refused("task id is a reserved Windows device name")
    return value


def is_sensitive_name(name: str) -> bool:
    lowered = name.lower()
    return any(fnmatch.fnmatch(lowered, pattern) for pattern in SENSITIVE_PATTERNS)


def normalize_relative(text) -> str:
    """Validate a path relative to the root and return it in POSIX form. Raises Refused."""
    if not isinstance(text, str) or not text:
        raise Refused("a file path must be a non-empty text")
    if len(text) > 400 or any(ord(ch) < 32 for ch in text):
        raise Refused("a file path is too long or contains control characters")
    unified = text.replace("\\", "/")
    if unified.startswith("/") or re.match(r"^[A-Za-z]:", unified) or unified.startswith("//"):
        raise Refused(f"file path {text!r} is absolute; give it relative to the root")
    parts = unified.split("/")
    for part in parts:
        if part in ("", "."):
            raise Refused(f"file path {text!r} has an empty or '.' component")
        if part == "..":
            raise Refused(f"file path {text!r} has a '..' component")
        if ":" in part:
            raise Refused(f"file path {text!r} has a ':' in a component (drive or stream syntax)")
        if part.endswith((" ", ".")):
            raise Refused(f"file path {text!r} has a component ending in a space or dot")
        if part.split(".")[0].lower() in RESERVED:
            raise Refused(f"file path {text!r} uses a reserved Windows device name")
        if is_sensitive_name(part):
            raise Refused(f"file path {text!r} matches the sensitive-name policy and is not accepted")
    return str(PurePosixPath(*parts))


def host_key(relative: str) -> str:
    """Equivalence key on this host (case-insensitive where the file system is)."""
    return os.path.normcase(relative)


def absolute_of(root: Path, relative: str) -> Path:
    return root.joinpath(*relative.split("/"))


def validate_root(text) -> Path:
    if not isinstance(text, str) or not text:
        raise Refused("the root must be a non-empty text")
    if os.path.isabs(text) is False:
        raise Refused("the root must be an absolute path")
    root = Path(os.path.abspath(text))
    if not os.path.lexists(root):
        raise Refused("the root does not exist")
    problem = link_in_chain(root)
    if problem:
        raise Refused(f"the root path goes through a symbolic link or junction ({problem}); give the real path")
    if not stat_module.S_ISDIR(os.lstat(root).st_mode):
        raise Refused("the root is not a directory")
    return root


def file_chain_problem(root: Path, relative: str) -> str | None:
    """A link among the existing components below the root, or a non-directory where a folder is needed."""
    current = root
    parts = relative.split("/")
    for index, part in enumerate(parts):
        current = current / part
        if not os.path.lexists(current):
            return None
        if is_link(current):
            return f"{'/'.join(parts[:index + 1])} is a symbolic link or junction"
        if index < len(parts) - 1 and not stat_module.S_ISDIR(os.lstat(current).st_mode):
            return f"{'/'.join(parts[:index + 1])} is not a directory"
    return None


def _open_binary(path):
    return open(path, "rb")


def fingerprint(root: Path, relative: str) -> dict:
    """Current state of one declared path. Never raises; unreliable reads become 'not_inspected'."""
    path = absolute_of(root, relative)
    try:
        problem = file_chain_problem(root, relative)
        if problem:
            return {"state": "not_inspected", "reason": problem}
        if not os.path.lexists(path):
            return {"state": "absent"}
        info = os.lstat(path)
        if not stat_module.S_ISREG(info.st_mode):
            return {"state": "not_inspected", "reason": "not an ordinary file"}
        if info.st_size > MAX_FILE_BYTES:
            return {"state": "not_inspected", "reason": f"larger than {MAX_FILE_BYTES} bytes"}
        digest = hashlib.sha256()
        total = 0
        with _open_binary(path) as handle:
            while True:
                chunk = handle.read(BLOCK)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_FILE_BYTES:
                    return {"state": "not_inspected", "reason": f"larger than {MAX_FILE_BYTES} bytes"}
                digest.update(chunk)
        if total != info.st_size:
            return {"state": "not_inspected", "reason": "the file changed while it was being read"}
        return {"state": "file", "size": total, "sha256": digest.hexdigest()}
    except OSError as exc:
        return {"state": "not_inspected", "reason": f"could not be read ({exc.__class__.__name__})"}


def compare_fingerprints(baseline: dict, current: dict) -> str:
    if baseline.get("state") == "not_inspected" or current.get("state") == "not_inspected":
        return "not_inspected"
    if baseline["state"] == "absent":
        return "unchanged" if current["state"] == "absent" else "created"
    if current["state"] == "absent":
        return "deleted"
    same = baseline["size"] == current["size"] and baseline["sha256"] == current["sha256"]
    return "unchanged" if same else "modified"


def fingerprint_valid(value) -> bool:
    if not isinstance(value, dict):
        return False
    state = value.get("state")
    if state == "absent":
        return set(value) == {"state"}
    if state == "file":
        return (set(value) == {"state", "size", "sha256"} and isinstance(value["size"], int)
                and not isinstance(value["size"], bool) and 0 <= value["size"] <= MAX_FILE_BYTES
                and isinstance(value["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is not None)
    if state == "not_inspected":
        return set(value) == {"state", "reason"} and isinstance(value["reason"], str) and len(value["reason"]) <= MAX_TEXT
    return False


# ----------------------------------------------------------------------------
# Record validation (used when reading and before writing)
# ----------------------------------------------------------------------------

def _text_ok(value, limit=MAX_TEXT) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def validate_record(record) -> list[str]:
    """Problems of a record as plain messages; empty means consistent. Never raises."""
    problems: list[str] = []

    def bad(message: str) -> None:
        problems.append(message)

    if not isinstance(record, dict):
        return ["the record is not a JSON object"]
    if record.get("schema_version") != SCHEMA_VERSION or isinstance(record.get("schema_version"), bool):
        return [f"unknown or missing schema_version (this tool reads version {SCHEMA_VERSION} only)"]
    expected = {"schema_version", "tool", "run_id", "revision", "created_at", "root", "limits", "tasks"}
    if set(record) != expected:
        bad("unexpected or missing top-level fields: " + ", ".join(sorted(set(record) ^ expected)))
    if record.get("tool") != "runstate":
        bad("tool is not 'runstate'")
    if not _text_ok(record.get("run_id"), 80):
        bad("run_id is missing")
    if not isinstance(record.get("revision"), int) or isinstance(record.get("revision"), bool) or record["revision"] < 1:
        bad("revision is not a positive integer")
    if not parse_time(record.get("created_at")):
        bad("created_at is not a timestamp with a time zone")
    if not _text_ok(record.get("root"), 1000) or not os.path.isabs(record.get("root", "")):
        bad("root is not an absolute path")
    tasks = record.get("tasks")
    if not isinstance(tasks, list):
        return problems + ["tasks is not a list"]
    if len(tasks) > MAX_TASKS:
        bad("too many tasks")
    seen_ids: set[str] = set()
    for index, task in enumerate(tasks[:MAX_TASKS]):
        label = f"task #{index + 1}"
        if not isinstance(task, dict):
            bad(f"{label} is not an object")
            continue
        task_id = task.get("id")
        if not isinstance(task_id, str) or not ID_RE.match(task_id):
            bad(f"{label} has an invalid id")
            continue
        label = f"task {task_id}"
        if task_id.lower() in seen_ids:
            bad(f"{label}: duplicate id")
        seen_ids.add(task_id.lower())
        fields = {"id", "description", "state", "files", "launched_at", "baseline", "end_confirmation", "history",
                  "reconciliations"}
        if set(task) != fields:
            bad(f"{label}: unexpected or missing fields: " + ", ".join(sorted(set(task) ^ fields)))
            continue
        problems.extend(_validate_task(task, label))
    return problems


def _validate_task(task: dict, label: str) -> list[str]:
    problems: list[str] = []

    def bad(message: str) -> None:
        problems.append(f"{label}: {message}")

    if not _text_ok(task["description"]):
        bad("description is empty or too long")
    state = task["state"]
    if not isinstance(state, str) or state not in STATES:
        bad("unknown state")
        return problems
    files = task["files"]
    keys: set[str] = set()
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES_PER_TASK:
        bad("files must be a list of 1 to %d paths" % MAX_FILES_PER_TASK)
        files = []
    for item in files:
        try:
            normalized = normalize_relative(item)
        except Refused as exc:
            bad(f"invalid file entry ({exc})")
            continue
        if normalized != item:
            bad(f"file path {item!r} is not in normalized form")
        if host_key(item) in keys:
            bad(f"file path {item!r} duplicates another entry on this host")
        keys.add(host_key(item))
    files = [item for item in files if isinstance(item, str)]  # non-text entries were reported above; keep hashable
    launched_at = task["launched_at"]
    baseline = task["baseline"]
    if launched_at is None:
        if baseline != {}:
            bad("a task that was never launched has a baseline")
    else:
        if not parse_time(launched_at):
            bad("launched_at is not a timestamp with a time zone")
        if not isinstance(baseline, dict) or set(baseline) != set(files):
            bad("baseline does not cover exactly the declared files")
        else:
            for path, value in baseline.items():
                if not fingerprint_valid(value):
                    bad(f"baseline of {path!r} is malformed")
    confirmation = task["end_confirmation"]
    if confirmation is not None:
        if launched_at is None:
            bad("an end confirmation exists for a task that was never launched")
        if (not isinstance(confirmation, dict) or set(confirmation) != {"method", "reference", "at"}
                or not _text_ok(confirmation.get("method")) or not _text_ok(confirmation.get("reference"))
                or not parse_time(confirmation.get("at"))):
            bad("end_confirmation needs a method, a reference and a timestamp")
    # history: must be a legal path through the table that ends in the current state
    history = task["history"]
    if not isinstance(history, list) or not history:
        bad("history is missing")
        return problems
    previous = None
    for number, entry in enumerate(history, 1):
        if (not isinstance(entry, dict) or set(entry) != {"at", "from", "to", "note"} or not parse_time(entry.get("at"))
                or not _text_ok(entry.get("note"))):
            bad(f"history entry {number} is malformed")
            return problems
        # types first: a state is text (or null for the creation entry), never a list, object or number
        origin, target = entry["from"], entry["to"]
        if not (origin is None or isinstance(origin, str)) or not isinstance(target, str) or \
                (isinstance(origin, str) and origin not in STATES) or target not in STATES:
            bad(f"history entry {number} has a 'from' or 'to' that is not a known state name")
            return problems
        if number == 1:
            if origin is not None or target != "pending":
                bad("history must start with the creation of a pending task")
        else:
            if origin != previous:
                bad(f"history entry {number} does not follow the previous state")
            if origin is None or target not in TRANSITIONS[origin]:
                bad(f"history entry {number}: {entry['from']} -> {entry['to']} is not an allowed transition")
        previous = entry["to"]
    if previous != state:
        bad("the last history entry does not match the current state")
    launched_in_history = any(e["to"] == "launched" for e in history)
    if launched_in_history != (launched_at is not None):
        bad("launched_at and the history disagree about whether the task was launched")
    if state == "pending" and launched_at is not None:
        bad("a pending task cannot have been launched")
    if state in ("launched", "end_reported", "unknown", "reconciled") and launched_at is None:
        bad(f"state {state} requires a launch")
    # reconciliations
    recs = task["reconciliations"]
    if not isinstance(recs, list):
        bad("reconciliations is not a list")
        return problems
    if state == "reconciled" and (not recs or confirmation is None):
        bad("state reconciled requires an end confirmation and at least one reconciliation")
    if recs and launched_at is None:
        bad("reconciliations exist for a task that was never launched")
    for number, rec in enumerate(recs, 1):
        problems.extend(_validate_reconciliation(rec, number, files, baseline if isinstance(baseline, dict) else {}, label))
    if recs and state != "reconciled":
        bad("reconciliations exist but the task is not in state reconciled")
    return problems


def _validate_reconciliation(rec, number: int, files: list, baseline: dict, label: str) -> list[str]:
    problems: list[str] = []

    def bad(message: str) -> None:
        problems.append(f"{label}: reconciliation {number}: {message}")

    if not isinstance(rec, dict) or set(rec) != {"at", "files"} or not parse_time(rec.get("at")) \
            or not isinstance(rec.get("files"), dict):
        bad("is malformed")
        return problems
    entries = rec["files"]
    if set(entries) != set(files):
        bad("does not cover exactly the declared files")
        return problems
    for path, item in entries.items():
        if (not isinstance(item, dict) or set(item) != {"current", "comparison", "declared", "method", "result",
                                                        "reference"}):
            bad(f"entry for {path!r} is malformed")
            continue
        if not fingerprint_valid(item["current"]):
            bad(f"current fingerprint of {path!r} is malformed")
            continue
        if item["comparison"] not in COMPARISONS or item["comparison"] == "not_inspected":
            bad(f"{path!r}: a file that could not be inspected cannot be part of a reconciliation")
            continue
        if path in baseline and fingerprint_valid(baseline[path]) and \
                compare_fingerprints(baseline[path], item["current"]) != item["comparison"]:
            bad(f"{path!r}: the recorded comparison contradicts the baseline and the recorded fingerprint")
        if item["declared"] not in DECLARED_FOR.get(item["comparison"], ()):
            bad(f"{path!r}: declared {item['declared']!r} contradicts the mechanical comparison "
                f"({item['comparison']})")
        for key in ("method", "result", "reference"):
            if not _text_ok(item[key]):
                bad(f"{path!r}: {key} is empty")
    return problems


# ----------------------------------------------------------------------------
# Reading and writing the record
# ----------------------------------------------------------------------------

def record_path_problem(record_path: Path) -> str | None:
    absolute = Path(os.path.abspath(record_path))
    problem = link_in_chain(absolute)
    if problem:
        return f"the record path goes through a symbolic link or junction ({problem}); give the real path"
    if not absolute.parent.is_dir():
        return "the record's folder does not exist"
    if os.path.lexists(absolute) and not stat_module.S_ISREG(os.lstat(absolute).st_mode):
        return "the record exists and is not an ordinary file"
    return None


def load(record_path: str) -> tuple[Path, dict, Path]:
    """Read and validate a record. Returns (record path, record, root). Never writes."""
    path = Path(os.path.abspath(record_path))
    problem = record_path_problem(path)
    if problem:
        raise Refused(problem)
    if not path.exists():
        raise Refused("the record does not exist", EXIT_PROBLEM)
    try:
        if path.stat().st_size > MAX_RECORD_BYTES:
            raise Refused("the record is too large")
        record = json.loads(path.read_text(encoding="utf-8"))
    except Refused:
        raise
    except (OSError, ValueError) as exc:
        raise Refused(f"the record cannot be read as JSON ({exc.__class__.__name__}); it was not rewritten")
    problems = validate_record(record)
    if problems:
        raise Refused("the record is inconsistent and was not rewritten: " + "; ".join(problems[:8]))
    root = validate_root(record["root"])
    return path, record, root


def _dump(record: dict) -> str:
    return json.dumps(record, indent=2, ensure_ascii=False) + "\n"


def write_atomically(path: Path, record: dict, *, create: bool = False) -> None:
    """Replace ``path`` through an exclusive temporary file in the same folder.

    With ``create`` the destination must not exist: it is claimed exclusively first, so an existing record
    is never overwritten. On any error the previous valid record stays and only this run's temporary file
    (and the placeholder it created) is removed.
    """
    placeholder = False
    if create:
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            raise Refused("the record already exists; it is never overwritten by init")
        os.close(descriptor)
        placeholder = True
    temporary = None
    try:
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(_dump(record))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
        if placeholder:
            try:
                if path.stat().st_size == 0:  # only the empty file this call created
                    os.unlink(path)
            except OSError:
                pass
        raise


def save(path: Path, record: dict, expected_revision: int) -> None:
    """Bump the revision and write. A revision that moved since the read is refused (not a lock)."""
    problems = validate_record({**record, "revision": expected_revision + 1})
    if problems:  # never persist an inconsistent record
        raise Refused("refused, nothing was written; the change would make the record inconsistent: "
                      + "; ".join(problems[:5]))
    try:
        on_disk = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Refused("the record changed or became unreadable while it was being updated; nothing was written")
    if not isinstance(on_disk, dict) or on_disk.get("revision") != expected_revision:
        raise Refused("the record was changed by another writer while this command ran; nothing was written")
    record["revision"] = expected_revision + 1
    write_atomically(path, record)


# ----------------------------------------------------------------------------
# Task logic
# ----------------------------------------------------------------------------

def find_task(record: dict, task_id: str) -> dict:
    for task in record["tasks"]:
        if task["id"].lower() == task_id.lower():
            return task
    raise Refused(f"no task with id {task_id!r}")


def move(task: dict, target: str, note: str) -> None:
    allowed = TRANSITIONS.get(task["state"], ())
    if target not in allowed:
        raise Refused(f"transition {task['state']} -> {target} is not allowed; from {task['state']} the allowed "
                      f"states are: {', '.join(allowed) or 'none'}")
    task["history"].append({"at": now(), "from": task["state"], "to": target, "note": note})
    task["state"] = target


def end_status(task: dict) -> str:
    if task["launched_at"] is None:
        return "not_launched"
    return "confirmed" if task["end_confirmation"] else "unknown"


def reassignment_advice(task: dict) -> str:
    if task["launched_at"] is None:
        return "nothing was launched for this task"
    if task["end_confirmation"] is None:
        return ("NOT SAFE to reassign its files: the end of the executor is not confirmed, so it may still write. "
                "This is advice; the tool cannot stop anyone")
    return "an end was declared (method and reference recorded); the tool does not reassign anything"


def cmd_init(args) -> dict:
    if not args.persist:
        raise Refused("init creates a file: pass --persist to request it explicitly (nothing is inferred from "
                      "earlier records or from .handoff/)")
    root = validate_root(args.root)
    path = Path(os.path.abspath(args.record))
    problem = record_path_problem(path)
    if problem:
        raise Refused(problem)
    if os.path.lexists(path):
        raise Refused("the record already exists; it is never overwritten by init")
    record = {"schema_version": SCHEMA_VERSION, "tool": "runstate", "run_id": f"{now()}-{secrets.token_hex(4)}",
              "revision": 1, "created_at": now(), "root": str(root), "limits": LIMITS_TEXT, "tasks": []}
    write_atomically(path, record, create=True)
    return {"record": str(path), "root": str(root), "revision": 1, "limits": LIMITS_TEXT}


def cmd_add_task(args) -> dict:
    path, record, root = load(args.record)
    task_id = check_id(args.id)
    description = check_text("description", args.description)
    if any(t["id"].lower() == task_id.lower() for t in record["tasks"]):
        raise Refused(f"task id {task_id!r} already exists")
    if len(record["tasks"]) >= MAX_TASKS:
        raise Refused("too many tasks")
    if not args.file:
        raise Refused("a task needs at least one --file")
    if len(args.file) > MAX_FILES_PER_TASK:
        raise Refused("too many files for one task")
    files, keys = [], set()
    for item in args.file:
        relative = normalize_relative(item)
        if host_key(relative) in keys:
            raise Refused(f"file path {item!r} duplicates another entry on this host")
        keys.add(host_key(relative))
        problem = file_chain_problem(root, relative)
        if problem:
            raise Refused(f"file path {item!r}: {problem}")
        if os.path.normcase(str(absolute_of(root, relative))) == os.path.normcase(str(path)):
            raise Refused(f"file path {item!r} is the record itself")
        files.append(relative)
    record["tasks"].append({"id": task_id, "description": description, "state": "pending", "files": files,
                            "launched_at": None, "baseline": {}, "end_confirmation": None,
                            "history": [{"at": now(), "from": None, "to": "pending", "note": "task added"}],
                            "reconciliations": []})
    save(path, record, record["revision"])
    return task_summary(record["tasks"][-1])


def cmd_launch(args) -> dict:
    path, record, root = load(args.record)
    task = find_task(record, args.id)
    if task["state"] != "pending":
        raise Refused(f"only a pending task can be launched (state: {task['state']}); a baseline is immutable")
    baseline = {rel: fingerprint(root, rel) for rel in task["files"]}
    move(task, "launched", "launch recorded by the coordinator; baseline captured")
    task["launched_at"] = task["history"][-1]["at"]
    task["baseline"] = baseline
    save(path, record, record["revision"])
    out = task_summary(task)
    out["not_inspected_at_launch"] = [r for r, f in baseline.items() if f["state"] == "not_inspected"]
    if out["not_inspected_at_launch"]:
        out["warning"] = ("some files could not be inspected at launch (not read as absent or equal); the task "
                          "cannot be reconciled while they stay not inspectable")
    return out


def cmd_transition(args) -> dict:
    path, record, _ = load(args.record)
    task = find_task(record, args.id)
    note = check_text("note", args.note)
    target = args.to
    if target == "pending" and task["launched_at"] is not None:
        raise Refused("a task that was launched cannot return to pending")
    if target == "unknown" and task["launched_at"] is None:
        raise Refused("a task that was never launched has no executor whose end can be unknown")
    if target == "unknown" and task["end_confirmation"] is not None:
        raise Refused("an end was already declared for this task; unknown is for ends that are not confirmed")
    if target == "end_reported" and task["launched_at"] is None:
        raise Refused("a task that was never launched cannot have an end reported")
    if task["state"] == "blocked" and target == "end_reported" and task["end_confirmation"] is None:
        raise Refused("unblocking to end_reported needs a declared end; an unconfirmed end returns to unknown")
    move(task, target, note)
    save(path, record, record["revision"])
    return task_summary(task)


def cmd_confirm_end(args) -> dict:
    path, record, _ = load(args.record)
    task = find_task(record, args.id)
    if task["launched_at"] is None:
        raise Refused("only a launched task has an executor whose end can be declared")
    if task["end_confirmation"] is not None:
        raise Refused("an end was already declared for this task")
    method = check_text("method", args.method)
    reference = check_text("reference", args.reference)
    task["end_confirmation"] = {"method": method, "reference": reference, "at": now()}
    save(path, record, record["revision"])
    return task_summary(task)


def current_comparison(root: Path, task: dict) -> dict:
    out = {}
    for rel in task["files"]:
        current = fingerprint(root, rel)
        out[rel] = {"baseline": task["baseline"].get(rel), "current": current,
                    "comparison": compare_fingerprints(task["baseline"][rel], current)}
    return out


def load_inspections(path: str, task: dict) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"the inspections file cannot be read as JSON ({exc.__class__.__name__})")
    if not isinstance(data, list) or not all(isinstance(i, dict) for i in data):
        raise Refused("the inspections file must be a JSON list of objects: path, declared, method, result, reference")
    by_key: dict[str, dict] = {}
    for item in data:
        if set(item) != {"path", "declared", "method", "result", "reference"}:
            raise Refused("each inspection needs exactly: path, declared, method, result, reference")
        relative = normalize_relative(item["path"])
        key = host_key(relative)
        if key in by_key:
            raise Refused(f"two inspections for {item['path']!r}")
        by_key[key] = {"path": relative, "declared": item["declared"], "method": check_text("method", item["method"]),
                       "result": check_text("result", item["result"]),
                       "reference": check_text("reference", item["reference"])}
    declared_keys = {host_key(f): f for f in task["files"]}
    missing = [f for k, f in declared_keys.items() if k not in by_key]
    extra = [v["path"] for k, v in by_key.items() if k not in declared_keys]
    if missing or extra:
        raise Refused("the inspections must cover exactly the files of the task"
                      + (f"; missing: {', '.join(missing)}" if missing else "")
                      + (f"; not part of the task: {', '.join(extra)}" if extra else ""))
    return {declared_keys[k]: v for k, v in by_key.items()}


def cmd_reconcile(args) -> dict:
    path, record, root = load(args.record)
    task = find_task(record, args.id)
    if task["launched_at"] is None:
        raise Refused("only a launched task can be reconciled")
    if task["end_confirmation"] is None:
        raise Refused("the end of this executor is not confirmed (state: %s); reconciliation needs an explicit end "
                      "declaration with method and reference (confirm-end). Blocking the task does not remove "
                      "that uncertainty" % task["state"])
    if task["state"] not in ("end_reported", "reconciled"):
        raise Refused(f"a task in state {task['state']} cannot be reconciled; it must be end_reported (or "
                      "reconciled, to replace a stale reconciliation)")
    inspections = load_inspections(args.inspections, task)
    entries = {}
    for rel in task["files"]:
        current = fingerprint(root, rel)
        comparison = compare_fingerprints(task["baseline"][rel], current)
        item = inspections[rel]
        if comparison == "not_inspected":
            raise Refused(f"{rel}: the tool could not inspect this file now or at launch; reconciliation needs a "
                          "calculated fingerprint or absence")
        if item["declared"] not in DECLARED:
            raise Refused(f"{rel}: declared must be one of {', '.join(DECLARED)}")
        if item["declared"] not in DECLARED_FOR[comparison]:
            raise Refused(f"{rel}: declared {item['declared']!r} contradicts the mechanical comparison "
                          f"({comparison}); nothing was written")
        entries[rel] = {"current": current, "comparison": comparison, "declared": item["declared"],
                        "method": item["method"], "result": item["result"], "reference": item["reference"]}
    when = now()
    task["reconciliations"].append({"at": when, "files": entries})
    if task["state"] == "end_reported":
        move(task, "reconciled", "reconciled: end declared, every file compared and inspected")
    else:
        task["history"].append({"at": when, "from": "reconciled", "to": "reconciled", "note": "re-reconciled"})
    save(path, record, record["revision"])
    return task_summary(task)


def reconciliation_current(root: Path, task: dict) -> tuple[bool, list[str]]:
    """Whether the last reconciliation still matches the files now, and the paths that differ."""
    if not task["reconciliations"]:
        return False, []
    last = task["reconciliations"][-1]["files"]
    differing = []
    for rel in task["files"]:
        now_fp = fingerprint(root, rel)
        if now_fp.get("state") == "not_inspected" or now_fp != last[rel]["current"]:
            differing.append(rel)
    return not differing, differing


def task_summary(task: dict) -> dict:
    return {"id": task["id"], "description": task["description"], "state": task["state"],
            "launched": task["launched_at"] is not None, "end": end_status(task),
            "files": list(task["files"]), "reassignment": reassignment_advice(task)}


def cmd_compare(args) -> dict:
    _, record, root = load(args.record)
    task = find_task(record, args.id)
    if task["launched_at"] is None:
        raise Refused("the task was never launched, so it has no baseline")
    return {"id": task["id"], "state": task["state"], "files": current_comparison(root, task),
            "note": "Mechanical comparison only. A modified file may be correct, defective or partial; "
                    "'not_inspected' is neither absent nor equal. Nothing was written."}


def cmd_status(args) -> dict:
    _, record, root = load(args.record)
    groups = {"reconciled_current": [], "reconciled_stale": [], "awaiting_reconciliation": [],
              "end_unknown": [], "blocked": [], "pending_not_launched": []}
    tasks_out = []
    blockers: list[str] = []
    for task in record["tasks"]:
        info = task_summary(task)
        if task["launched_at"] is None:
            group = "blocked" if task["state"] == "blocked" else "pending_not_launched"
        elif task["state"] == "reconciled":
            current, differing = reconciliation_current(root, task)
            group = "reconciled_current" if current else "reconciled_stale"
            if differing:
                info["changed_since_reconciliation"] = differing
        elif task["state"] == "blocked":
            group = "blocked"
        elif task["end_confirmation"] is None:
            group = "end_unknown"
        else:
            group = "awaiting_reconciliation"
        info["group"] = group
        groups[group].append(task["id"])
        tasks_out.append(info)
        if group not in ("reconciled_current", "pending_not_launched"):
            blockers.append(f"{task['id']}: {group.replace('_', ' ')}"
                            + (" (end not confirmed; do not reassign its files)"
                               if task["launched_at"] and task["end_confirmation"] is None else ""))
        elif group == "pending_not_launched":
            blockers.append(f"{task['id']}: pending, not launched (not counted as launched work)")
    launched = [t for t in tasks_out if t["launched"]]
    complete = bool(launched) and all(t["group"] == "reconciled_current" for t in launched)
    return {"launched_tasks": len(launched), "all_launched_reconciled_and_current": complete,
            "no_launched_task_recorded": not launched, "groups": groups, "open_items": blockers, "tasks": tasks_out,
            "statement": NOT_ACCEPTANCE, "limits": LIMITS_TEXT}


def cmd_validate(args) -> dict:
    path = Path(os.path.abspath(args.record))
    problem = record_path_problem(path)
    if problem:
        raise Refused(problem)
    if not path.exists():
        raise Refused("the record does not exist", EXIT_PROBLEM)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"the record cannot be read as JSON ({exc.__class__.__name__})")
    problems = validate_record(record)
    if problems:
        raise Refused("invalid record: " + "; ".join(problems[:10]))
    return {"valid": True, "tasks": len(record["tasks"]), "note": "Schema, transitions and declared consistency "
            "only. Nothing about activity or about the truth of declarations. Nothing was written."}


def render_status_text(result: dict) -> str:
    lines = [f"launched tasks: {result['launched_tasks']}",
             f"all launched tasks reconciled and current: {'yes' if result['all_launched_reconciled_and_current'] else 'NO'}"]
    if result["no_launched_task_recorded"]:
        lines.append("(no launched task is recorded, so nothing is reconciled)")
    for name, ids in result["groups"].items():
        lines.append(f"{name}: {', '.join(ids) if ids else '-'}")
    if result["open_items"]:
        lines.append("open items:")
        lines.extend(f"  - {item}" for item in result["open_items"])
    lines.append(result["statement"])
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="runstate", description=(__doc__ or "").split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p, with_id=False):
        p.add_argument("--record", required=True, help="explicit path of the run's JSON record")
        if with_id:
            p.add_argument("--id", required=True, help="task id")

    init = sub.add_parser("init", help="create a new record (never overwrites)")
    common(init)
    init.add_argument("--root", required=True, help="absolute working root; task files are relative to it")
    init.add_argument("--persist", action="store_true", help="explicit request to create the record file")
    add = sub.add_parser("add-task", help="add a pending task")
    common(add, True)
    add.add_argument("--description", required=True)
    add.add_argument("--file", action="append", help="file relative to the root (repeat)")
    launch = sub.add_parser("launch", help="pending -> launched; capture the baseline")
    common(launch, True)
    trans = sub.add_parser("transition", help="declare end_reported, unknown, blocked or pending")
    common(trans, True)
    trans.add_argument("--to", required=True, choices=TRANSITION_TARGETS_BY_COMMAND)
    trans.add_argument("--note", required=True)
    confirm = sub.add_parser("confirm-end", help="declare that the executor ended (method and reference)")
    common(confirm, True)
    confirm.add_argument("--method", required=True)
    confirm.add_argument("--reference", required=True)
    reconcile = sub.add_parser("reconcile", help="declare the inspection of every file of a launched task")
    common(reconcile, True)
    reconcile.add_argument("--inspections", required=True,
                           help="JSON list of {path, declared, method, result, reference}, one per file")
    compare = sub.add_parser("compare", help="read-only: baseline vs current content")
    common(compare, True)
    status = sub.add_parser("reconciliation-status", help="read-only: what is reconciled and what is open")
    common(status)
    status.add_argument("--format", choices=("json", "text"), default="json")
    validate = sub.add_parser("validate", help="read-only: check the record")
    common(validate)
    return parser


COMMANDS = {"init": cmd_init, "add-task": cmd_add_task, "launch": cmd_launch, "transition": cmd_transition,
            "confirm-end": cmd_confirm_end, "reconcile": cmd_reconcile, "compare": cmd_compare,
            "reconciliation-status": cmd_status, "validate": cmd_validate}


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return EXIT_PROBLEM if exc.code else EXIT_OK
    try:
        result = COMMANDS[args.command](args)
    except Refused as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}, ensure_ascii=False))
        return exc.code
    except OSError as exc:
        print(json.dumps({"ok": False, "problem": f"{exc.__class__.__name__}: the operation failed; the last valid "
                          "record was kept"}))
        return EXIT_PROBLEM
    if args.command == "reconciliation-status" and args.format == "text":
        print(render_status_text(result))
    else:
        print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    if args.command == "reconciliation-status":
        return EXIT_OK if result["all_launched_reconciled_and_current"] else EXIT_REFUSED
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
