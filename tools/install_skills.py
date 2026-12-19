#!/usr/bin/env python3
"""Local installer for the six PMC skills and, optionally, the seven PMC agents: preview first, never overwrite
personal changes.

  py -3 -B tools/install_skills.py --target <skills folder>                  preview (writes nothing)
  py -3 -B tools/install_skills.py --target <skills folder> --apply          install or update
  py -3 -B tools/install_skills.py --target <skills folder> --list-backups   list recoverable installs
  py -3 -B tools/install_skills.py --target <skills folder> --recover <id>   preview a recovery
  py -3 -B tools/install_skills.py --target <skills folder> --recover <id> --apply

  Agents (optional, separate and explicit): add --agents-target <agents folder> (for example ~/.claude/agents).
  It is never derived from --target. Alone it manages only the agents; with --target both are planned and
  nothing is written if either is blocked. Backups and recovery of the agents are selected with
  --kind agents (default: skills).

Scope. The target is an explicit, existing skills folder (for example ~/.claude/skills).
Only the six PMC skills (doctor.SKILLS) and this tool's own metadata folder are ever
read or written there. Other skills (for example ``synced``) are never listed, read
or changed. There is no download, no network, no hook, no marketplace and no
configuration of Claude or Codex. Nothing is executed from the manifest or from the
files; no process is started.

Agents. The seven files in doctor.AGENT_FILES (pmc-backend.md ... pmc-ux-ui.md) are an explicit inventory: no
pattern is expanded, the agents folder is never listed, and no other file in it (another agent, a neighbor's
definition) is read, compared, adopted or changed. Each agent is one flat file, so a manifest or backup path must be
exactly one of the seven names. The agents folder has its own ``.pmc-installer/`` with a separate manifest
(``"kind": "agents"``) and backups. The skills manifest keeps its format, so an installation made before this
version is read as it always was and its record is not touched by a run that only manages agents. Backed-up agent
files are stored as ``files/<name>.bak`` so that a copy is never an agent definition that a client could discover.
The same rules per file apply (new, adopt, identical, update, CONFLICT); there is no "foreign" or "retired" for
agents because nothing else in the folder is looked at.

Ownership. The metadata lives in ``<target>/.pmc-installer/``:
  manifest.json          format_version and the SHA-256 of every file this tool installed
  backups/<id>/          one folder per apply: record.json, manifest.before.json (if there
                         was one) and files/<skill>/... (the files that were replaced)
The manifest records ownership only. It cannot authorize anything: every path in it
(or in a backup record) must be ``<one of the six skills>/<safe relative path>``; one
that is not makes the manifest invalid and nothing is written. A backup record is
untrusted data too: where a backup lives is never taken from it. It is derived from the
validated path (``files/<skill>/<path>``, and ``manifest.before.json``); a record that
names anything else is invalid, and every component of the derived location is checked
(links are rejected) before a byte is read. The manifest that an install will write is
decided and recorded durably, as a hash, before the first destination changes, so a
later failure to update the record never makes recovery refuse that install's own manifest.

Rules per file (source = this checkout, target = the installed copy):
  missing in the target                            new       created
  same content, no record                          adopt     recorded as installed by this tool
  same content, recorded                           identical nothing to do
  differs, recorded and unchanged since the install update    replaced (after a backup)
  differs, recorded and changed by the user         CONFLICT
  differs, no record                                CONFLICT
  extra file that is not in the source              foreign   kept and listed; never adopted
  file the source no longer has                     retired   kept and listed as pending
Any conflict, invalid input or incomplete inspection blocks the whole run, in every
skill: nothing is written. There is deliberately no --force.

Writing. Before the first change: a preflight of every destination and every
directory traversed (links, junctions and non-ordinary files are rejected), then a
recoverable copy of each file that will be replaced and of the previous manifest, in a
new backup folder that never reuses an earlier one. Each file is written through a new
exclusively created temporary file and moved into place. The installation as a whole is
NOT atomic: if a write fails, the run stops and reports exactly what was applied and
what is pending, and keeps the backup. ``--recover <id>`` restores that install only for
files that still equal what it wrote; a file changed afterwards is a conflict and is left
alone. Link checks are point-in-time checks, not isolation against a file system that
changes concurrently.

Exit codes: 0 done (or nothing to do), 1 blocked by a conflict or invalid input (nothing
written), 2 inspection incomplete, bad arguments, missing dependency, or a failure while
applying (the report says what was applied). 2 wins over 1.

A failure while applying -- including one preparing the backup of the second target after the first was
written -- always ends with a structured report and exit 2. Its ``failure`` section names the target that
failed, what was already applied (with the backup ids), what was not attempted, and the ``--recover``
commands for the applied target(s). There is no automatic rollback, and nothing is claimed to be atomic or
"not written" once something was written. The agents source, like the agents target, is rejected when it or
any ancestor is a link, before anything in it is validated or read.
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
import sys
from pathlib import Path

import doctor
import evidence

try:
    import sync_pmc_scripts as sync
except ImportError as _exc:  # PyYAML missing: validate_skills cannot be imported
    sync = None

vs = doctor.vs

FORMAT_VERSION = 1
META_DIR = ".pmc-installer"
MANIFEST_NAME = "manifest.json"
BACKUPS_DIR = "backups"
RECORD_NAME = "record.json"
MANIFEST_BEFORE = "manifest.before.json"
ID_RE = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{4}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
MAX_JSON_BYTES = 4 * 1024 * 1024
EXIT_OK, EXIT_BLOCKED, EXIT_FAILED = 0, 1, 2
SKILLS = doctor.SKILLS
AGENT_FILES = doctor.AGENT_FILES
KINDS = ("skills", "agents")
AGENTS_GROUP = "agents"


class Stop(Exception):
    """The run cannot continue; carries the exit code."""

    def __init__(self, message: str, code: int = EXIT_FAILED):
        super().__init__(message)
        self.code = code


# ----------------------------------------------------------------------------
# Paths and hashes
# ----------------------------------------------------------------------------

def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def key_problem(key, kind: str = "skills") -> str | None:
    """A skills path must be '<one of the six skills>/<safe relative path>'; an agents path is one of the seven names."""
    if not isinstance(key, str) or not key or len(key) > 300:
        return "a path is empty, too long or not text"
    if "\\" in key or key.startswith("/") or re.match(r"^[A-Za-z]:", key) or "\x00" in key:
        return "a path is absolute or uses a backslash"
    if kind == "agents":
        return None if key in AGENT_FILES else "a path is not one of the seven PMC agent files"
    parts = key.split("/")
    if len(parts) < 2 or parts[0] not in SKILLS:
        return "a path is not inside one of the six PMC skills"
    for part in parts:
        if part in ("", ".", "..") or doctor._is_sensitive(part):
            return "a path has an empty, relative or sensitive-looking segment"
    return None


def backup_rel(key: str) -> str:
    """Where the backup of a replaced file lives inside a backup folder. An agent copy never ends in .md."""
    return f"files/{key}" if "/" in key else f"files/{key}.bak"


def destination(target: Path, key: str) -> Path:
    path = target.joinpath(*key.split("/"))
    if "/" not in key:  # an agent: one flat file, exactly one of the seven names, directly inside the target
        if key not in AGENT_FILES or os.path.abspath(path.parent) != os.path.abspath(target):
            raise Stop("a destination left the agents folder or is not one of the seven agents", EXIT_BLOCKED)
        return path
    skill_root = os.path.abspath(target / key.split("/")[0])
    if os.path.commonpath([skill_root, os.path.abspath(path)]) != skill_root:  # defense in depth
        raise Stop("a destination left its skill folder", EXIT_BLOCKED)
    return path


def chain_problem(target: Path, key: str) -> str | None:
    """lstat only: every existing component of the destination must be an ordinary directory or file."""
    current = target
    parts = key.split("/")
    for index, part in enumerate(parts):
        current = current / part
        if not os.path.lexists(current):
            return None
        shown = "/".join(parts[: index + 1])
        if vs.is_link(current):
            return f"{shown} is a symbolic link or junction"
        mode = os.lstat(current).st_mode
        if index == len(parts) - 1:
            if not stat_module.S_ISREG(mode):
                return f"{shown} exists and is not an ordinary file"
        elif not stat_module.S_ISDIR(mode):
            return f"{shown} exists and is not a directory"
    return None


def read_backup_piece(folder: Path, parts: list[str]):
    """Read one file inside a backup folder, after checking every component with lstat.

    Returns (bytes or None, kind, message) where kind is None, "invalid" (a link) or "incomplete".
    """
    wanted = folder.joinpath(*parts)
    link = evidence.ancestor_link_problem(wanted)
    if link:
        return None, "invalid", link
    current = folder
    for index, part in enumerate(parts):
        current = current / part
        shown = "/".join(parts[: index + 1])
        if not os.path.lexists(current):
            return None, "incomplete", f"{shown} is missing"
        mode = os.lstat(current).st_mode
        if index == len(parts) - 1:
            if not stat_module.S_ISREG(mode):
                return None, "incomplete", f"{shown} is not an ordinary file"
        elif not stat_module.S_ISDIR(mode):
            return None, "incomplete", f"{shown} is not a directory"
    try:
        return wanted.read_bytes(), None, ""
    except OSError as exc:
        return None, "incomplete", "/".join(parts) + f" cannot be read ({exc.__class__.__name__})"


def read_json(path: Path):
    if evidence.component_problem(path, False, path.parent):
        raise Stop(f"{path.name} is not an ordinary file", EXIT_BLOCKED)
    if path.stat().st_size > MAX_JSON_BYTES:
        raise Stop(f"{path.name} is larger than {MAX_JSON_BYTES} bytes", EXIT_BLOCKED)
    return json.loads(path.read_text(encoding="utf-8"))


def json_bytes(data) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=True, sort_keys=True) + "\n").encode("utf-8")


# ----------------------------------------------------------------------------
# Manifest
# ----------------------------------------------------------------------------

def load_manifest(target: Path, kind: str = "skills"):
    """Return (manifest or None, problems). An invalid manifest never authorizes anything."""
    meta = target / META_DIR
    path = meta / MANIFEST_NAME
    problems = []
    for item, want_dir in ((meta, True), (path, False)):
        problem = evidence.component_problem(item, want_dir, target)
        if problem:
            return None, [f"manifest: {problem}"]
    if not os.path.lexists(path):
        return None, []
    try:
        data = read_json(path)
    except Stop as stop:
        return None, [f"manifest: {stop}"]
    except (OSError, ValueError):
        return None, ["manifest: it cannot be read as JSON"]
    if (not isinstance(data, dict) or data.get("format_version") != FORMAT_VERSION
            or data.get("kind", "skills") != kind):
        return None, [f"manifest: unsupported format (expected format_version {FORMAT_VERSION}"
                      + (", kind agents)" if kind == "agents" else ")")]
    files = data.get("files")
    if not isinstance(files, dict):
        return None, ["manifest: 'files' is missing or not an object"]
    for key, digest in files.items():
        bad = key_problem(key, kind)
        if bad:
            return None, [f"manifest: {bad}; it was ignored for safety and nothing will be written"]
        if not isinstance(digest, str) or not SHA_RE.match(digest):
            return None, ["manifest: a recorded hash is not a SHA-256"]
    return data, problems


# ----------------------------------------------------------------------------
# Source inspection
# ----------------------------------------------------------------------------

def inspect_source(source_root: Path):
    """Return (info per skill, invalid messages, inspection messages, packaging status)."""
    info, invalid, incomplete = {}, [], []
    problem = evidence.ancestor_link_problem(source_root)  # lstat only: before anything is listed or read
    if problem:
        return info, [f"source: {problem}; it was rejected and not read"], incomplete, ("error", "")
    if not source_root.is_dir() or vs.is_link(source_root):
        return info, ["source root is not an ordinary directory"], incomplete, ("error", "")
    for skill in SKILLS:
        presence = doctor.check_presence("source", source_root, skill)
        if presence["status"] != "pass":
            invalid.append(f"source {skill}: {presence['reason']}")
            continue
        tree = doctor.inspect_tree(source_root / skill)
        if tree["errors"]:
            incomplete.append(f"source {skill}: the path inspection could not complete")
            continue
        if tree["links"] or tree["sensitive"] or not tree["files"]:
            invalid.append(f"source {skill}: links, sensitive-looking names or no files were found")
            continue
        result = vs.validate_skill(source_root / skill)
        if result.errors:
            invalid.append(f"source {skill}: {len(result.errors)} structural error(s) from validate_skills")
            continue
        hashed = doctor.hash_files(source_root / skill, tree["files"])
        if hashed["errors"]:
            incomplete.append(f"source {skill}: some files could not be read")
            continue
        info[skill] = {"files": tree["files"], "hashes": hashed["hashes"]}
    return info, invalid, incomplete, packaging_status(source_root)


def packaging_status(source_root: Path):
    """The packaged copies of the tools inside pmc must match their sources (checkouts only)."""
    repo = source_root.parent
    if not (repo / "tools" / "sync_pmc_scripts.py").is_file():
        return "not_applicable", "the source is not a checkout with tools/"
    code, messages = sync.sync(repo, write=False)
    if code == sync.EXIT_OK:
        return "ok", ""
    if code == sync.EXIT_DIFFERS:
        return "mismatch", "; ".join(m.split(" (")[0] for m in messages if not m.startswith("up to date"))
    return "error", "; ".join(messages)


# ----------------------------------------------------------------------------
# Plan
# ----------------------------------------------------------------------------

def make_plan(source_root: Path, target: Path) -> dict:
    plan = {"skills": {}, "ops": [], "invalid": [], "conflicts": [], "incomplete": [], "foreign_count": 0,
            "packaging": ("not_checked", ""), "manifest": "absent", "manifest_data": None,
            "source_info": {}, "created_dirs": []}
    problem = evidence.ancestor_link_problem(target)
    if problem:
        plan["invalid"].append(f"target: {problem}")
        return plan
    if not target.is_dir() or evidence.component_problem(target, True, target.parent):
        plan["invalid"].append("target: it is not an existing ordinary directory (create it first)")
        return plan

    manifest, manifest_problems = load_manifest(target)
    plan["invalid"].extend(manifest_problems)
    plan["manifest"] = "invalid" if manifest_problems else ("absent" if manifest is None else
                                                            f"present ({len(manifest['files'])} files)")
    plan["manifest_data"] = manifest
    managed = dict(manifest["files"]) if manifest else {}

    info, invalid, incomplete, packaging = inspect_source(source_root)
    plan["source_info"], plan["packaging"] = info, packaging
    plan["invalid"].extend(invalid)
    plan["incomplete"].extend(incomplete)
    if packaging[0] in ("mismatch", "error"):
        plan["invalid"].append(f"packaging: the copies of the tools inside pmc do not match their sources "
                               f"({packaging[1]}); run tools/sync_pmc_scripts.py --write first")
    if manifest_problems:
        return plan  # an invalid manifest authorizes nothing: no comparison against it

    for skill in SKILLS:
        if skill not in info:
            continue
        entry = {"files": [], "foreign": [], "retired": []}
        plan["skills"][skill] = entry
        source_files = info[skill]["files"]
        hashes = info[skill]["hashes"]
        skill_dir = target / skill
        tree = None
        if os.path.lexists(skill_dir):
            problem = evidence.component_problem(skill_dir, True, target)
            if problem:
                plan["invalid"].append(f"target {problem}")
                continue
            tree = doctor.inspect_tree(skill_dir)
            if tree["errors"]:
                plan["incomplete"].append(f"target {skill}: the path inspection could not complete")
                continue
        present = set(tree["files"]) if tree else set()
        readable = [rel for rel in source_files if rel in present]
        target_hashes = {}
        if readable:
            hashed = doctor.hash_files(skill_dir, readable)
            if hashed["errors"]:
                plan["incomplete"].append(f"target {skill}: some files could not be read")
                continue
            target_hashes = hashed["hashes"]
        for rel in source_files:
            key = f"{skill}/{rel}"
            source_sha = hashes[rel]
            problem = chain_problem(target, key)
            if problem:
                plan["invalid"].append(f"target {problem}")
                entry["files"].append({"path": rel, "state": "invalid"})
                continue
            exists = os.path.lexists(destination(target, key))
            if not exists:
                entry["files"].append({"path": rel, "state": "new"})
                plan["ops"].append({"skill": skill, "rel": rel, "key": key, "action": "create",
                                    "prev_sha": None, "new_sha": source_sha})
                continue
            if rel not in target_hashes:
                plan["incomplete"].append(f"target {key}: the file could not be inspected")
                continue
            current, recorded = target_hashes[rel], managed.get(key)
            if current == source_sha:
                if recorded is None or recorded != current:
                    entry["files"].append({"path": rel, "state": "adopt"})
                    plan["ops"].append({"skill": skill, "rel": rel, "key": key, "action": "adopt",
                                        "prev_sha": current, "new_sha": source_sha})
                else:
                    entry["files"].append({"path": rel, "state": "identical"})
            elif recorded is not None and current == recorded:
                entry["files"].append({"path": rel, "state": "update"})
                plan["ops"].append({"skill": skill, "rel": rel, "key": key, "action": "update",
                                    "prev_sha": current, "new_sha": source_sha})
            else:
                reason = ("modified since the last install" if recorded is not None
                          else "differs from the source and has no install record")
                entry["files"].append({"path": rel, "state": "conflict", "reason": reason})
                plan["conflicts"].append(f"{key}: {reason}")
        source_set = set(source_files)
        if tree:
            for rel in sorted(present - source_set):
                key = f"{skill}/{rel}"
                if key in managed:
                    entry["retired"].append(rel)
                else:
                    entry["foreign"].append({"path": rel, "kind": "file"})
            for rel in tree["sensitive"]:
                entry["foreign"].append({"path": rel, "kind": "sensitive-looking name, not read"})
            for rel in tree["links"]:
                entry["foreign"].append({"path": rel, "kind": "link, not followed"})
        plan["foreign_count"] += len(entry["foreign"])
    # directories that the creations will need
    needed = []
    for op in plan["ops"]:
        if op["action"] != "create":
            continue
        parts = op["key"].split("/")[:-1]
        for index in range(1, len(parts) + 1):
            relative = "/".join(parts[:index])
            if not os.path.lexists(target.joinpath(*relative.split("/"))) and relative not in needed:
                needed.append(relative)
    plan["created_dirs"] = needed
    return plan


def inspect_agent_source(source_root: Path):
    """Return (info, invalid messages, inspection messages). Only the seven named files are looked at."""
    info, invalid, incomplete = {}, [], []
    problem = evidence.ancestor_link_problem(source_root)  # lstat only: before anything is validated or read
    if problem:
        return info, [f"agents source: {problem}; it was rejected and not read"], incomplete
    if not source_root.is_dir() or vs.is_link(source_root):
        return info, ["agents source root is not an ordinary directory"], incomplete
    hashes = {}
    for name in AGENT_FILES:
        presence = doctor.check_agent_presence("source", source_root, name)
        if presence["status"] != "pass":
            invalid.append(f"source {name}: {presence['reason']}")
            continue
        errors = vs.validate_agent(source_root / name).errors
        if errors:
            invalid.append(f"source {name}: {len(errors)} structural error(s) from validate_skills (agent)")
            continue
        hashed = doctor.hash_files(source_root, [name])
        if hashed["errors"]:
            incomplete.append(f"source {name}: the file could not be read")
            continue
        hashes[name] = hashed["hashes"][name]
    if not invalid and not incomplete:
        info[AGENTS_GROUP] = {"files": list(AGENT_FILES), "hashes": hashes}
    return info, invalid, incomplete


def make_agent_plan(source_root: Path, target: Path) -> dict:
    """The plan for the explicit agents folder. It stats and hashes the seven names and lists nothing else."""
    plan = {"skills": {}, "ops": [], "invalid": [], "conflicts": [], "incomplete": [], "foreign_count": 0,
            "packaging": ("not_applicable", "agents have no packaged copies"), "manifest": "absent",
            "manifest_data": None, "source_info": {}, "created_dirs": [], "kind": "agents"}
    problem = evidence.ancestor_link_problem(target)
    if problem:
        plan["invalid"].append(f"agents target: {problem}")
        return plan
    if not target.is_dir() or evidence.component_problem(target, True, target.parent):
        plan["invalid"].append("agents target: it is not an existing ordinary directory (create it first)")
        return plan
    if os.path.normcase(os.path.abspath(source_root)) == os.path.normcase(os.path.abspath(target)):
        plan["invalid"].append("agents target: it is the same folder as the agents source")
        return plan
    manifest, manifest_problems = load_manifest(target, "agents")
    plan["invalid"].extend(manifest_problems)
    plan["manifest"] = "invalid" if manifest_problems else ("absent" if manifest is None else
                                                            f"present ({len(manifest['files'])} files)")
    plan["manifest_data"] = manifest
    managed = dict(manifest["files"]) if manifest else {}
    info, invalid, incomplete = inspect_agent_source(source_root)
    plan["source_info"] = info
    plan["invalid"].extend(invalid)
    plan["incomplete"].extend(incomplete)
    if manifest_problems or AGENTS_GROUP not in info:
        return plan
    entry = {"files": [], "foreign": [], "retired": []}
    plan["skills"][AGENTS_GROUP] = entry
    hashes = info[AGENTS_GROUP]["hashes"]
    for name in AGENT_FILES:
        source_sha = hashes[name]
        problem = chain_problem(target, name)
        if problem:
            plan["invalid"].append(f"agents target {problem}")
            entry["files"].append({"path": name, "state": "invalid"})
            continue
        if not os.path.lexists(destination(target, name)):
            entry["files"].append({"path": name, "state": "new"})
            plan["ops"].append({"skill": "", "rel": name, "key": name, "action": "create",
                                "prev_sha": None, "new_sha": source_sha})
            continue
        hashed = doctor.hash_files(target, [name])
        if hashed["errors"] or name not in hashed["hashes"]:
            plan["incomplete"].append(f"agents target {name}: the file could not be inspected")
            continue
        current, recorded = hashed["hashes"][name], managed.get(name)
        if current == source_sha:
            if recorded is None or recorded != current:
                entry["files"].append({"path": name, "state": "adopt"})
                plan["ops"].append({"skill": "", "rel": name, "key": name, "action": "adopt",
                                    "prev_sha": current, "new_sha": source_sha})
            else:
                entry["files"].append({"path": name, "state": "identical"})
        elif recorded is not None and current == recorded:
            entry["files"].append({"path": name, "state": "update"})
            plan["ops"].append({"skill": "", "rel": name, "key": name, "action": "update",
                                "prev_sha": current, "new_sha": source_sha})
        else:
            reason = ("modified since the last install" if recorded is not None
                      else "differs from the source and has no install record")
            entry["files"].append({"path": name, "state": "conflict", "reason": reason})
            plan["conflicts"].append(f"{name}: {reason}")
    return plan


def targets_overlap(first: Path, second: Path) -> bool:
    """True if the two folders are the same or one is inside the other (they would share metadata)."""
    a, b = os.path.normcase(os.path.abspath(first)), os.path.normcase(os.path.abspath(second))
    try:
        return os.path.commonpath([a, b]) in (a, b)
    except ValueError:  # different drives
        return False


def blockers(plan: dict) -> tuple[int, str]:
    if plan["incomplete"]:
        return EXIT_FAILED, "inspection_incomplete"
    if plan["invalid"]:
        return EXIT_BLOCKED, "invalid"
    if plan["conflicts"]:
        return EXIT_BLOCKED, "conflict"
    return EXIT_OK, "ok"


# ----------------------------------------------------------------------------
# Apply
# ----------------------------------------------------------------------------

def meta_paths(target: Path):
    meta = target / META_DIR
    return meta, meta / BACKUPS_DIR, meta / MANIFEST_NAME


def build_manifest(plan: dict, backup_id: str) -> bytes:
    """The manifest this install will write. Decided before any destination changes."""
    files = dict(plan["manifest_data"]["files"]) if plan["manifest_data"] else {}
    agents = plan.get("kind") == "agents"
    for skill, entry in plan["skills"].items():
        for row in entry["files"]:
            if row["state"] in ("identical", "new", "update", "adopt"):
                key = row["path"] if agents else skill + "/" + row["path"]
                files[key] = plan["source_info"][skill]["hashes"][row["path"]]
    body = {"format_version": FORMAT_VERSION, "installer": "pmc-install-skills", "updated_at": now(),
            "last_install": backup_id, "files": files}
    if agents:
        body["kind"] = "agents"  # the skills manifest keeps the format it always had
    return json_bytes(body)


def prepare_backup(target: Path, plan: dict) -> tuple[str, Path, dict, bytes]:
    """Preflight the metadata folders, then create a new backup folder and its durable record."""
    meta, backups, manifest_path = meta_paths(target)
    problems = [evidence.component_problem(p, True, target) for p in (meta, backups)]
    problems = [p for p in problems if p]
    if problems:
        raise Stop("metadata preflight failed: " + "; ".join(problems), EXIT_BLOCKED)
    meta.mkdir(exist_ok=True)
    backups.mkdir(exist_ok=True)
    for _ in range(8):
        backup_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(2)
        folder = backups / backup_id
        try:
            os.mkdir(folder)  # exclusive: an earlier backup is never reused
        except FileExistsError:
            continue
        break
    else:
        raise Stop("could not create an unused backup folder; nothing was changed")
    before = {"present": os.path.lexists(manifest_path), "sha256": None, "backup": None}
    if before["present"]:
        data = manifest_path.read_bytes()
        before["sha256"], before["backup"] = sha_bytes(data), MANIFEST_BEFORE
        with open(folder / MANIFEST_BEFORE, "xb") as handle:
            handle.write(data)
    ops = []
    for op in plan["ops"]:
        item = {"path": op["key"], "action": op["action"], "prev_sha": op["prev_sha"], "new_sha": op["new_sha"],
                "backup": None}
        if op["action"] == "update":
            current = destination(target, op["key"]).read_bytes()
            if sha_bytes(current) != op["prev_sha"]:
                raise Stop(f"{op['key']} changed while the backup was prepared; nothing was changed")
            item["backup"] = backup_rel(op["key"])
            backup_file = folder.joinpath(*item["backup"].split("/"))
            backup_file.parent.mkdir(parents=True, exist_ok=True)
            with open(backup_file, "xb") as handle:  # exclusive: never overwrites a backup
                handle.write(current)
        ops.append(item)
    manifest_bytes = build_manifest(plan, backup_id)
    record = {"format_version": FORMAT_VERSION, "id": backup_id, "started_at": now(), "status": "applying",
              "manifest_before": before, "manifest_after_sha256": sha_bytes(manifest_bytes),
              "created_dirs": plan["created_dirs"], "ops": ops}
    if plan.get("kind") == "agents":
        record["kind"] = "agents"
    with open(folder / RECORD_NAME, "xb") as handle:  # durable before the first destination is touched
        handle.write(json_bytes(record))
    return backup_id, folder, record, manifest_bytes


def write_record(folder: Path, record: dict) -> None:
    sync._write_replacing(folder / RECORD_NAME, json_bytes(record))


def apply_plan(source_root: Path, target: Path, plan: dict) -> dict:
    """Apply the plan. Returns the report; never raises for a failed write."""
    writes = [op for op in plan["ops"] if op["action"] in ("create", "update")]
    report = {"applied": [], "pending": [], "adopted": [], "backup_id": None, "error": None, "manifest": "unchanged"}
    if not plan["ops"]:
        return report
    try:
        backup_id, folder, record, manifest_bytes = prepare_backup(target, plan)
    except OSError as exc:  # nothing of this target's destination was touched yet; metadata folders may exist
        report["error"] = (f"could not prepare the backup ({exc.__class__.__name__}: {exc}); no installed file of "
                           f"this target was changed (metadata folders may have been created)")
        report["pending"] = [op["key"] for op in writes]
        report["manifest"] = "not written"
        return report
    report["backup_id"] = backup_id
    report["pending"] = [op["key"] for op in writes]
    try:
        for dir_key in plan["created_dirs"]:
            path = target.joinpath(*dir_key.split("/"))
            problem = chain_problem(target, dir_key + "/x")  # components above must still be ordinary
            if problem and not problem.startswith(dir_key + "/x"):
                raise OSError(problem)
            os.makedirs(path, exist_ok=True)
        for op in writes:
            source_file = source_root / op["skill"] / op["rel"]
            if vs.is_link(source_file):
                raise OSError(f"{op['key']}: the source became a link")
            data = source_file.read_bytes()
            if sha_bytes(data) != op["new_sha"]:
                raise OSError(f"{op['key']}: the source changed after the preview")
            problem = chain_problem(target, op["key"])
            if problem:
                raise OSError(problem)
            dest = destination(target, op["key"])
            if op["action"] == "create" and os.path.lexists(dest):
                raise OSError(f"{op['key']}: a file appeared after the preview")
            if op["action"] == "update" and sha_bytes(dest.read_bytes()) != op["prev_sha"]:
                raise OSError(f"{op['key']}: the file changed after the preview")
            sync._write_replacing(dest, data)
            report["applied"].append(op["key"])
            report["pending"].remove(op["key"])
        report["adopted"] = [op["key"] for op in plan["ops"] if op["action"] == "adopt"]
        sync._write_replacing(meta_paths(target)[2], manifest_bytes)  # exactly the bytes whose hash is recorded
        report["manifest"] = "written"
        record["status"] = "complete"
        write_record(folder, record)
    except (OSError, Stop) as exc:
        report["error"] = f"{exc.__class__.__name__}: {exc}"
        if report["manifest"] != "written":
            report["manifest"] = "not written"
        record["status"] = "failed"
        record["applied"] = list(report["applied"])
        record["error"] = report["error"]
        try:
            write_record(folder, record)
        except OSError:
            pass  # the backup and the first record already hold what recovery needs
    return report


# ----------------------------------------------------------------------------
# Recovery
# ----------------------------------------------------------------------------

def list_backups(target: Path) -> list[dict]:
    meta, backups, _ = meta_paths(target)
    result = []
    if evidence.component_problem(meta, True, target) or evidence.component_problem(backups, True, target):
        return result
    if not os.path.lexists(backups):
        return result
    for name in sorted(os.listdir(backups)):
        if not ID_RE.match(name):
            continue
        if evidence.component_problem(backups / name, True, target):  # a link is never crossed to read a record
            result.append({"id": name, "status": "rejected (link or not a directory)", "started_at": ""})
            continue
        status, started = "unreadable", ""
        try:
            record = read_json(backups / name / RECORD_NAME)
            status, started = record.get("status", "unknown"), str(record.get("started_at", ""))
        except (Stop, OSError, ValueError, AttributeError):
            pass
        result.append({"id": name, "status": status, "started_at": started})
    return sorted(result, key=lambda item: (item["started_at"], item["id"]))  # the id suffix is random


def plan_recovery(target: Path, backup_id: str, kind: str = "skills") -> dict:
    plan = {"id": backup_id, "actions": [], "conflicts": [], "invalid": [], "incomplete": [], "record": None,
            "folder": None}
    if not ID_RE.match(backup_id or ""):
        plan["invalid"].append("the backup id is not valid")
        return plan
    meta, backups, manifest_path = meta_paths(target)
    folder = backups / backup_id
    problems = [evidence.component_problem(p, True, target) for p in (meta, backups, folder)]
    problems = [p for p in problems if p]
    if problems or not os.path.lexists(folder):
        plan["invalid"].append("; ".join(problems) if problems else "that backup does not exist")
        return plan
    try:
        record = read_json(folder / RECORD_NAME)
    except (Stop, OSError, ValueError):
        plan["invalid"].append("the backup record cannot be read")
        return plan
    if (not isinstance(record, dict) or record.get("format_version") != FORMAT_VERSION or
            record.get("id") != backup_id or not isinstance(record.get("ops"), list) or
            record.get("kind", "skills") != kind):
        plan["invalid"].append("the backup record has an unsupported format")
        return plan
    before = record.get("manifest_before")
    after = record.get("manifest_after_sha256")
    if (not isinstance(before, dict) or not isinstance(before.get("present"), bool)
            or (before["present"] and not (isinstance(before.get("sha256"), str) and SHA_RE.match(before["sha256"])))
            or before.get("backup") != (MANIFEST_BEFORE if before["present"] else None)
            or (after is not None and not (isinstance(after, str) and SHA_RE.match(after)))):
        plan["invalid"].append("backup record: the manifest fields are not valid")
        return plan
    created_dirs = record.get("created_dirs", [])
    if not isinstance(created_dirs, list) or any(not isinstance(item, str) for item in created_dirs):
        plan["invalid"].append("backup record: the created directories are not valid")
        return plan
    for op in record["ops"]:
        bad = key_problem(op.get("path"), kind) if isinstance(op, dict) else "an operation is not an object"
        if bad:
            plan["invalid"].append(f"backup record: {bad}")
            return plan
        if op.get("action") not in ("create", "update", "adopt"):
            plan["invalid"].append("backup record: unknown action")
            return plan
        # The location of a backup is never taken from the record: it is derived from the validated path,
        # and the record may only repeat it exactly.
        if op.get("backup") != (backup_rel(op["path"]) if op["action"] == "update" else None):
            plan["invalid"].append("backup record: a backup location is not the expected one")
            return plan
        for field in ("new_sha",) + (("prev_sha",) if op["action"] != "create" else ()):
            if not isinstance(op.get(field), str) or not SHA_RE.match(op[field]):
                plan["invalid"].append("backup record: a hash is not a SHA-256")
                return plan
    for item in record.get("created_dirs", []):
        if kind == "agents" or key_problem(item + "/x"):
            plan["invalid"].append("backup record: a created directory is not allowed")
            return plan
    plan["record"], plan["folder"] = record, folder

    for op in record["ops"]:
        if op["action"] == "adopt":
            continue
        key = op["path"]
        problem = chain_problem(target, key)
        if problem:
            plan["invalid"].append(f"target {problem}")
            continue
        dest = destination(target, key)
        if os.path.lexists(dest):
            hashed = doctor.hash_files(dest.parent, [dest.name])
            if hashed["errors"] or dest.name not in hashed["hashes"]:
                plan["incomplete"].append(f"{key}: the file could not be inspected")
                continue
            current = hashed["hashes"][dest.name]
        else:
            current = None
        if op["action"] == "create":
            if current == op["new_sha"]:
                plan["actions"].append({"path": key, "do": "remove"})
            elif current is None:
                plan["actions"].append({"path": key, "do": "none"})
            else:
                plan["conflicts"].append(f"{key}: changed after that install")
        else:  # update
            if current == op["new_sha"]:
                data, piece_kind, message = read_backup_piece(folder, backup_rel(key).split("/"))
                if piece_kind == "invalid":
                    plan["invalid"].append(f"backup of {key}: {message}")
                elif piece_kind:
                    plan["incomplete"].append(f"backup of {key}: {message}")
                elif sha_bytes(data) != op["prev_sha"]:
                    plan["incomplete"].append(f"backup of {key}: it is damaged")
                else:
                    plan["actions"].append({"path": key, "do": "restore", "data": data})
            elif current == op["prev_sha"]:
                plan["actions"].append({"path": key, "do": "none"})
            else:
                plan["conflicts"].append(f"{key}: changed after that install")

    before_sha = before.get("sha256") if before["present"] else None
    manifest_key = META_DIR + "/" + MANIFEST_NAME
    problem = evidence.component_problem(manifest_path, False, target)
    if problem:
        plan["invalid"].append(f"manifest: {problem}")
    else:
        current_manifest = sha_bytes(manifest_path.read_bytes()) if os.path.lexists(manifest_path) else None
        if current_manifest == before_sha:  # this install never replaced it (or it was already restored)
            plan["actions"].append({"path": manifest_key, "do": "none"})
        elif after is not None and current_manifest == after:  # exactly the manifest this install decided to write
            if not before["present"]:
                plan["actions"].append({"path": manifest_key, "do": "remove-manifest"})
            else:
                data, piece_kind, message = read_backup_piece(folder, [MANIFEST_BEFORE])
                if piece_kind == "invalid":
                    plan["invalid"].append(f"manifest backup: {message}")
                elif piece_kind:
                    plan["incomplete"].append(f"manifest backup: {message}")
                elif sha_bytes(data) != before["sha256"]:
                    plan["incomplete"].append("manifest backup: it is damaged")
                else:
                    plan["actions"].append({"path": manifest_key, "do": "restore-manifest", "data": data})
        else:  # anything else changed it after that install: never accepted, never overwritten
            plan["conflicts"].append("manifest: it changed after that install (a later install exists? recover that one first)")
    return plan


def apply_recovery(target: Path, plan: dict) -> dict:
    report = {"restored": [], "removed": [], "failed": None}
    try:
        for action in plan["actions"]:
            if action["do"] == "restore":
                sync._write_replacing(destination(target, action["path"]), action["data"])
                report["restored"].append(action["path"])
            elif action["do"] == "remove":
                os.unlink(destination(target, action["path"]))
                report["removed"].append(action["path"])
            elif action["do"] == "restore-manifest":
                sync._write_replacing(meta_paths(target)[2], action["data"])
                report["restored"].append(action["path"])
            elif action["do"] == "remove-manifest":
                os.unlink(meta_paths(target)[2])
                report["removed"].append(action["path"])
        for dir_key in sorted(plan["record"].get("created_dirs", []), key=lambda k: -k.count("/")):
            path = target.joinpath(*dir_key.split("/"))
            try:
                if os.path.isdir(path) and not vs.is_link(path):
                    os.rmdir(path)  # only if empty; anything left (user files) keeps it
            except OSError:
                pass
    except OSError as exc:
        report["failed"] = f"{exc.__class__.__name__}: {exc}"
    return report


# ----------------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------------

def plan_summary(plan: dict) -> dict:
    counts = {"new": 0, "update": 0, "adopt": 0, "identical": 0, "conflict": 0, "invalid": 0}
    for entry in plan["skills"].values():
        for row in entry["files"]:
            counts[row["state"]] = counts.get(row["state"], 0) + 1
    counts["foreign"] = plan["foreign_count"]
    counts["retired"] = sum(len(e["retired"]) for e in plan["skills"].values())
    return counts


def install_report(mode: str, source_root: Path, target: Path, plan: dict, code: int, kind: str, applied=None,
                   wrote_any: bool | None = None) -> dict:
    if wrote_any is None:
        wrote_any = bool(applied and (applied.get("applied") or applied.get("manifest") == "written"))
    if mode == "preview" or (code and not wrote_any):
        first_note = "Nothing was written."
    elif code and wrote_any:
        first_note = ("Some files were written before the failure; see 'failure' for what was applied, what is "
                      "pending and how to recover. There is no automatic rollback.")
    else:
        first_note = ""
    return {
        "tool": "pmc-install-skills", "format_version": FORMAT_VERSION, "mode": mode,
        "source": str(source_root), "target": str(target), "result": kind, "exit_code": code,
        "packaging": {"status": plan["packaging"][0], "detail": plan["packaging"][1]},
        "manifest": plan["manifest"],
        "summary": plan_summary(plan),
        "skills": plan["skills"],
        "invalid": plan["invalid"], "conflicts": plan["conflicts"], "inspection": plan["incomplete"],
        "applied": applied,
        "notes": [first_note,
                  "Retired files are never deleted by this version; they are listed as pending."],
    }


def applied_extra_lines(applied: dict, label: str = "") -> list[str] | None:
    """Lines for a target that was not attempted or whose backup could not be prepared; None otherwise."""
    if applied.get("not_attempted"):
        return [f"NOT ATTEMPTED{label}: a failure in the first target stopped the run. Pending "
                f"({len(applied['pending'])}): " + ", ".join(applied["pending"])]
    if applied["error"] and not applied["backup_id"]:
        return [f"FAILED{label}: {applied['error']}",
                f"Pending ({len(applied['pending'])}): " + ", ".join(applied["pending"])]
    return None


def failure_lines(failure: dict) -> list[str]:
    lines = ["", f"FAILED in the {failure['target']} target ({failure['folder']}): {failure['error']}"]
    for name, backup_id in failure["applied"].items():
        lines.append(f"  Already applied in the {name} target (backup id {backup_id}).")
    if failure["not_attempted"]:
        lines.append("  Not attempted: " + ", ".join(failure["not_attempted"]) + ".")
    lines.append("  No automatic rollback was made, and later edits of yours are never reverted.")
    for command in failure["recovery"]:
        lines.append(f"  To undo what was applied (preview first, then add --apply): {command}")
    return lines


def render_agents(report: dict) -> list[str]:
    """The agents section of a text report. Files are the seven named ones; nothing else was looked at."""
    lines = ["", "Agents (explicit inventory of seven files; other files in the folder are not listed or read)",
             f"source:    {report['source']}", f"target:    {report['target']}", f"manifest:  {report['manifest']}"]
    labels = {"new": "new       ", "identical": "identical ", "update": "update    ", "adopt": "adopt     ",
              "conflict": "CONFLICT  ", "invalid": "INVALID   "}
    for entry in report["skills"].values():
        for row in entry["files"]:
            extra = f"  ({row['reason']})" if row.get("reason") else ""
            lines.append(f"  {labels.get(row['state'], row['state'])}{row['path']}{extra}")
    for title, key in (("INVALID", "invalid"), ("CONFLICTS", "conflicts"), ("INSPECTION INCOMPLETE", "inspection")):
        if report[key]:
            lines += ["", f"{title} (agents):"] + [f"  - {m}" for m in report[key]]
    lines += ["", "Summary (agents): " + (", ".join(f"{v} {k}" for k, v in report["summary"].items() if v) or "nothing")]
    applied = report.get("applied")
    extra = applied_extra_lines(applied, " (agents)") if applied else None
    if extra:
        lines += extra
    elif applied and applied["backup_id"]:
        lines += [f"Backup id (agents): {applied['backup_id']}",
                  f"Applied ({len(applied['applied'])}): " + ", ".join(applied["applied"]),
                  f"Adopted ({len(applied['adopted'])}): " + ", ".join(applied["adopted"]),
                  f"Manifest: {applied['manifest']}"]
        if applied["pending"]:
            lines.append(f"PENDING ({len(applied['pending'])}): " + ", ".join(applied["pending"]))
        if applied["error"]:
            lines += [f"FAILED: {applied['error']}",
                      f"Nothing else was changed. To undo what was applied: --kind agents --recover {applied['backup_id']}"]
    elif applied:
        lines.append("Nothing to apply for the agents: no file is new, updated or adopted.")
    return lines


def render_install(report: dict) -> str:
    if "skills" not in report:  # only the agents were requested
        lines = [f"PMC installer - {report['mode']}" + (" (nothing is written)" if report["mode"] == "preview" else "")]
        lines += render_agents(report["agents"])
        if report.get("failure"):
            lines += failure_lines(report["failure"])
        lines += ["", f"Result: {report['result'].upper()} (exit {report['exit_code']})"]
        return "\n".join(lines) + "\n"
    lines = [f"PMC installer - {report['mode']}" + (" (nothing is written)" if report["mode"] == "preview" else ""),
             f"source:    {report['source']}", f"target:    {report['target']}",
             f"packaging: {report['packaging']['status']}" +
             (f" ({report['packaging']['detail']})" if report["packaging"]["detail"] else ""),
             f"manifest:  {report['manifest']}", ""]
    labels = {"new": "new       ", "identical": "identical ", "update": "update    ", "adopt": "adopt     ",
              "conflict": "CONFLICT  ", "invalid": "INVALID   "}
    for skill, entry in report["skills"].items():
        lines.append(skill)
        for row in entry["files"]:
            extra = f"  ({row['reason']})" if row.get("reason") else ""
            lines.append(f"  {labels.get(row['state'], row['state'])}{row['path']}{extra}")
        for item in entry["foreign"]:
            lines.append(f"  foreign   {item['path']}  ({item['kind']}; kept, never adopted)")
        for rel in entry["retired"]:
            lines.append(f"  retired   {rel}  (no longer in the source; kept, listed as pending)")
    for title, key in (("INVALID", "invalid"), ("CONFLICTS", "conflicts"), ("INSPECTION INCOMPLETE", "inspection")):
        if report[key]:
            lines += ["", f"{title}:"] + [f"  - {m}" for m in report[key]]
    s = report["summary"]
    lines += ["", "Summary: " + (", ".join(f"{v} {k}" for k, v in s.items() if v) or "nothing")]
    applied = report.get("applied")
    extra = applied_extra_lines(applied) if applied else None
    if extra:
        lines += extra
    elif applied and not applied["backup_id"]:
        lines.append("Nothing to apply: no file is new, updated or adopted.")
    elif applied:
        lines += ["", f"Backup id: {applied['backup_id']}",
                  f"Applied ({len(applied['applied'])}): " + ", ".join(applied["applied"]),
                  f"Adopted ({len(applied['adopted'])}): " + ", ".join(applied["adopted"]),
                  f"Manifest: {applied['manifest']}"]
        if applied["pending"]:
            lines.append(f"PENDING ({len(applied['pending'])}): " + ", ".join(applied["pending"]))
        if applied["error"]:
            lines += [f"FAILED: {applied['error']}",
                      f"Nothing else was changed. To undo what was applied: --recover {applied['backup_id']}"]
    if report.get("agents"):
        lines += render_agents(report["agents"])
    if report.get("failure"):
        lines += failure_lines(report["failure"])
    lines += ["", f"Result: {report['result'].upper()} (exit {report['exit_code']})"]
    return "\n".join(lines) + "\n"


def render_recovery(report: dict) -> str:
    lines = [f"PMC installer - recover {report['id']}" + ("" if report["applied"] else " (preview; nothing is written)"),
             f"target: {report['target']}" + (" (agents folder)" if report.get("kind") == "agents" else ""), ""]
    for action in report["actions"]:
        lines.append(f"  {action['do']:<17}{action['path']}")
    for title, key in (("INVALID", "invalid"), ("CONFLICTS", "conflicts"), ("INSPECTION INCOMPLETE", "inspection")):
        if report[key]:
            lines += ["", f"{title}:"] + [f"  - {m}" for m in report[key]]
    if report.get("done"):
        done = report["done"]
        lines += ["", f"Restored: {', '.join(done['restored'])}", f"Removed: {', '.join(done['removed'])}"]
        if done["failed"]:
            lines.append(f"FAILED: {done['failed']} (run the same recovery again: it is safe to repeat)")
    lines += ["", f"Result: {report['result'].upper()} (exit {report['exit_code']})"]
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    default_source = Path(__file__).resolve().parent.parent / "skills"
    default_agents = Path(__file__).resolve().parent.parent / "agents"
    parser = argparse.ArgumentParser(
        description="Install or update the six PMC skills into an explicit skills folder and, optionally, the seven "
                    "PMC agents into an explicit agents folder. Preview by default.",
        epilog="Exit codes: 0 ok, 1 blocked by a conflict or invalid input, 2 inspection incomplete, bad "
               "arguments, or a failure while applying. There is no --force.")
    parser.add_argument("--target", type=Path, default=None,
                        help="the existing skills folder to install into (for example ~/.claude/skills)")
    parser.add_argument("--agents-target", type=Path, default=None,
                        help="optional and explicit: the existing agents folder (for example ~/.claude/agents). "
                             "Never derived from --target; it must not be the same folder or inside it")
    parser.add_argument("--agents-source-root", type=Path, default=default_agents,
                        help=f"the folder with the source agents (default: {default_agents})")
    parser.add_argument("--kind", choices=KINDS, default="skills",
                        help="which target --list-backups and --recover act on (default: skills)")
    parser.add_argument("--source-root", type=Path, default=default_source,
                        help=f"the folder with the source skills (default: {default_source})")
    parser.add_argument("--apply", action="store_true", help="write the changes (default: preview only)")
    parser.add_argument("--recover", metavar="ID", help="undo one install by its backup id (preview unless --apply)")
    parser.add_argument("--list-backups", action="store_true", help="list the recoverable installs (read only)")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    return parser


def emit(args, report: dict, text: str) -> None:
    sys.stdout.write((json.dumps(report, indent=2, ensure_ascii=True, default=str) + "\n") if args.format == "json" else text)


def run(args) -> int:
    if vs is None or sync is None:
        report = {"tool": "pmc-install-skills", "result": "incomplete", "exit_code": EXIT_FAILED,
                  "error": "PyYAML or validate_skills.py cannot be imported; the installer is incomplete. "
                           "Install PyYAML yourself; this tool never installs it."}
        emit(args, report, report["error"] + "\n")
        return EXIT_FAILED
    target = Path(os.path.abspath(args.target)) if args.target is not None else None
    agents_target = Path(os.path.abspath(args.agents_target)) if args.agents_target is not None else None
    source_root = Path(os.path.abspath(args.source_root))
    agents_source = Path(os.path.abspath(args.agents_source_root))
    managed = agents_target if args.kind == "agents" else target  # what --list-backups and --recover act on

    if args.list_backups:
        items = list_backups(managed)
        text = "".join(f"{i['id']}  {i['status']}\n" for i in items) or "no backups\n"
        emit(args, {"tool": "pmc-install-skills", "backups": items, "exit_code": EXIT_OK}, text)
        return EXIT_OK

    if args.recover:
        target = managed
        problem = evidence.ancestor_link_problem(target)
        plan = plan_recovery(target, args.recover, args.kind) if not problem else {
            "id": args.recover, "actions": [], "conflicts": [], "invalid": [f"target: {problem}"], "incomplete": [],
            "record": None, "folder": None}
        code, kind = (EXIT_FAILED, "inspection_incomplete") if plan["incomplete"] else \
                     (EXIT_BLOCKED, "invalid") if plan["invalid"] else \
                     (EXIT_BLOCKED, "conflict") if plan["conflicts"] else (EXIT_OK, "ok")
        report = {"tool": "pmc-install-skills", "mode": "recover", "id": args.recover, "target": str(target),
                  "actions": [{"path": a["path"], "do": a["do"]} for a in plan["actions"]],
                  "invalid": plan["invalid"], "conflicts": plan["conflicts"], "inspection": plan["incomplete"],
                  "applied": False, "done": None}
        if args.kind == "agents":
            report["kind"] = "agents"
        if code == EXIT_OK and args.apply:
            done = apply_recovery(target, plan)
            report["applied"], report["done"] = True, done
            if done["failed"]:
                code, kind = EXIT_FAILED, "failed"
        report["result"], report["exit_code"] = kind, code
        emit(args, report, render_recovery(report))
        return code

    plan = make_plan(source_root, target) if target is not None else None
    agent_plan = make_agent_plan(agents_source, agents_target) if agents_target is not None else None
    if agent_plan is not None and target is not None and targets_overlap(target, agents_target):
        agent_plan["invalid"].append("the agents target is the same folder as the skills target or inside it (or "
                                     "the reverse); they would share one metadata folder")
    plans = [item for item in (plan, agent_plan) if item is not None]
    rank = {"ok": 0, "conflict": 1, "invalid": 2, "inspection_incomplete": 3}
    results = [blockers(item) for item in plans]
    code, kind = max(results, key=lambda pair: rank[pair[1]])
    mode = "apply" if args.apply else "preview"
    applied = agent_applied = None
    failure = None
    if code == EXIT_OK and args.apply:
        order = [("skills", plan, source_root, target, "--target"),
                 ("agents", agent_plan, agents_source, agents_target, "--agents-target")]
        order = [row for row in order if row[1] is not None]
        results = {}
        for position, (which, item, src, tgt, flag) in enumerate(order):
            done, error = None, None
            try:
                done = apply_plan(src, tgt, item)
            except Stop as stop:
                error, item_code = str(stop), stop.code
                item["invalid"].append(error)
                wrote_before = any(r and (r["applied"] or r["manifest"] == "written") for r in results.values())
                if wrote_before:  # an earlier target already wrote: this is a failure, not "blocked, nothing written"
                    code, kind = EXIT_FAILED, "failed"
                else:
                    code, kind = item_code, "invalid" if item_code == EXIT_BLOCKED else "failed"
            except OSError as exc:  # defensive: apply_plan reports its own OSErrors
                error = f"{exc.__class__.__name__}: {exc}"
                code, kind = EXIT_FAILED, "failed"
            else:
                if done["error"]:
                    error = done["error"]
                    code, kind = EXIT_FAILED, "failed"
            results[which] = done
            if code != EXIT_OK:
                skipped = [row[0] for row in order[position + 1:]]
                for row in order[position + 1:]:
                    keys = [op["key"] for op in row[1]["ops"] if op["action"] in ("create", "update")]
                    results[row[0]] = {"applied": [], "pending": keys, "adopted": [], "backup_id": None, "error": None,
                                       "manifest": "unchanged", "not_attempted": True}
                if code == EXIT_FAILED:
                    commands = []
                    for name, result in results.items():
                        if result and result.get("backup_id") and (result["applied"] or result["manifest"] == "written"):
                            folder_flag = "--target" if name == "skills" else "--agents-target"
                            folder = target if name == "skills" else agents_target
                            extra = "" if name == "skills" else " --kind agents"
                            commands.append(f"install_skills.py {folder_flag} \"{folder}\"{extra} --recover "
                                            f"{result['backup_id']}")
                    failure = {"target": which, "folder": str(tgt), "error": error,
                               "applied": {name: r["backup_id"] for name, r in results.items()
                                           if r and r.get("backup_id") and (r["applied"] or r["manifest"] == "written")},
                               "not_attempted": skipped, "recovery": commands, "automatic_rollback": False}
                break
        applied, agent_applied = results.get("skills"), results.get("agents")
    wrote_any = any(r and (r["applied"] or r["manifest"] == "written") for r in (applied, agent_applied))
    if plan is not None:
        report = install_report(mode, source_root, target, plan, code, kind, applied, wrote_any)
        if agent_plan is not None:
            report["agents"] = install_report(mode, agents_source, agents_target, agent_plan, code, kind,
                                              agent_applied, wrote_any)
    else:
        report = {"tool": "pmc-install-skills", "format_version": FORMAT_VERSION, "mode": mode, "result": kind,
                  "exit_code": code,
                  "agents": install_report(mode, agents_source, agents_target, agent_plan, code, kind, agent_applied,
                                           wrote_any)}
    if failure:
        report["failure"] = failure
    emit(args, report, render_install(report))
    return code


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)  # argparse exits with 2 on invalid arguments
    if args.target is None and args.agents_target is None:
        parser.error("give --target (skills folder) and/or --agents-target (agents folder)")
    if (args.list_backups or args.recover) and (args.target if args.kind == "skills" else args.agents_target) is None:
        parser.error(f"--kind {args.kind} needs " + ("--target" if args.kind == "skills" else "--agents-target"))
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
