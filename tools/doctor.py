#!/usr/bin/env python3
"""Read-only local diagnostic for the PMC skills.

Compares the six PMC skills in a source root (default: ``skills/`` of this
repository) with the copies installed under an installed root, and reports
which external tools can be found. It checks installation and structure only.
It does not measure model quality, whether permissions are respected, or any
autonomous behavior.

Tool detection looks only in the ABSOLUTE entries of PATH, in order (``search_path``). It
never adds the current directory, skips empty and relative entries and an entry that is
the working directory, and reports what it omitted and why. Nothing is executed unless
``--probe-tools`` is given, and a file in the working directory is never probed. This is
not isolation: a tool in an absolute PATH entry that someone controls is still chosen.

Two modes:
  compare    (default) the installed copies are compared with an explicit source
             root (``--source-root``; by default the ``skills/`` folder of the
             checkout this file lives in). Only this mode can say the install is
             identical to a source. A source root that is the same directory as the
             installed root is refused: comparing a tree with itself proves nothing.
  installed  (``--installed-only``) checks the installed collection by itself:
             folders, path pre-inspection, structure and Markdown references through
             tools/validate_skills.py, and tool availability. No source is given, so
             it makes NO claim of equality or integrity; the comparison checks are
             reported as not_applicable. Used by ``/pmc doctor`` with the copy of this
             file packaged inside the pmc skill (skills/pmc/scripts/).

Agents (optional). With ``--agents-installed-root`` it also checks the seven PMC specialist agents
(an explicit inventory, vs.AGENT_FILES) in that explicit folder, never derived from the skills roots: presence
(lstat), structure (validate_skills.validate_agent: frontmatter and fields only) and, in compare mode, a SHA-256
comparison with the agents source. Only those seven names are looked at; the folder is never listed. Installed
only, without a source, it says nothing about equality or integrity.
Link scope for agents: the agents roots themselves and each agent file are rejected when they are links; like the
skills roots, the directories ABOVE the roots you pass are not inspected (a documented limit of this read-only tool;
the installer is stricter and rejects a link anywhere in its agents source and target paths).

Read-only: it repairs, copies, installs and writes nothing, and generates no
reports on disk. Only the six listed skill directories are read under each
root; other directories (other people's skills, profiles) are never listed or
opened.

Path pre-inspection. Before any file is opened or any validator runs, each
skill tree is walked once using only directory listings and ``lstat``. Every
path segment is checked, directories included: a segment whose name looks
sensitive (``.env*``, keys, ``credentials*``, ``*secret*``, ...) and every
symbolic link or Windows junction is recorded and NOT descended into or read.
A tree that is rejected, or whose pre-inspection could not complete, is neither
validated nor hashed; the reason is recorded in the report. Only trees with a
clean pre-inspection are handed to tools/validate_skills.py and hashed.

Concurrency limit: the pre-inspection and the later reads are not atomic. A path
can be replaced between the check and the read; this is a best-effort check at
one moment, not isolation against a file system that changes concurrently. The
directories above the roots you pass are not inspected.

Run it with ``-B`` so that Python writes no bytecode caches (a cache inside an
installed skill would show up as an extra file). It needs PyYAML (through
tools/validate_skills.py, which must sit next to this file); without it the
diagnostic cannot complete and says so (exit 2), never a pass. It never installs
the dependency.

Check statuses: pass, fail, skipped, not_applicable. A failed check has a kind:
``invalid`` (the installation or source is wrong, different or rejected) or
``error`` (the diagnostic could not inspect something, for example an access
error: an incomplete inspection, which is not the same as an invalid install).

Exit codes:
  0  the required checks passed
  1  invalid installation or differences found
  2  invalid arguments, or the diagnostic could not complete
When differences and errors coexist the result is 2: an incomplete inspection
cannot vouch for the differences list, which is still printed in full.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import platform
import shutil
import stat as stat_module
import subprocess
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

try:
    import validate_skills as vs
    VALIDATOR_ERROR: str | None = None
except ImportError as _exc:  # PyYAML missing, or the module is not importable
    vs = None
    VALIDATOR_ERROR = f"{_exc.__class__.__name__}: {_exc}"

SCHEMA_VERSION = 1
EXIT_OK = 0
EXIT_INVALID = 1
EXIT_INCOMPLETE = 2

# Explicit list on purpose: this phase has no configurable registry.
SKILLS = ("handoff", "implement-task", "plan-task", "pmc", "qa-browser", "review-changes")
SKILL_FILE = "SKILL.md"
# The seven specialist agents, an explicit inventory defined next to the validator. Only these file names are ever
# looked at inside an agents folder; the folder is never listed.
AGENT_FILES = vs.AGENT_FILES if vs is not None else ()

MAX_ENTRIES = 5000
MAX_FILE_BYTES = 16 * 1024 * 1024
PROBE_TIMEOUT_SECONDS = 5
UNSAFE_CMD_CHARS = set('&|<>^%!"\r\n\x00')
SENSITIVE_PATTERNS = (
    ".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*", "id_ed25519*", "id_ecdsa*",
    "credentials*", "*secret*", "*.kdbx", ".npmrc", ".netrc", ".ssh", ".aws", ".gnupg",
)
TOOLS = (("git", "git"), ("agent-browser", "agent-browser"))
TOOL_IMPACT = {
    "git": "review-changes and handoff need Git; the other skills are unaffected",
    "agent-browser": "QA with qa-browser (and `pmc qa`) is not available; planning, review and the other skills are unaffected",
}
DISCLAIMER = (
    "Checks installation and structure only. It does not measure model quality, "
    "permission compliance or autonomous behavior. A detected tool version is not proof of compatibility."
)


# ----------------------------------------------------------------------------
# Report building
# ----------------------------------------------------------------------------

def make_check(name, status, reason, *, skill=None, scope=None, kind=None, required=True, details=None):
    assert status in ("pass", "fail", "skipped", "not_applicable")
    assert kind in (None, "invalid", "error")
    scope = scope or (f"skill:{skill}" if skill else "global")
    return {
        "id": f"{scope}:{name}",
        "scope": scope,
        "skill": skill,
        "name": name,
        "status": status,
        "kind": kind if status == "fail" else None,
        "required": required,
        "reason": reason,
        "details": details or {},
    }


def _fail(name, reason, *, kind, **kw):
    return make_check(name, "fail", reason, kind=kind, **kw)


def _sanitize_message(message: str) -> str:
    """Drop YAML parser detail, which can quote lines of the file."""
    marker = "invalid YAML frontmatter"
    if marker in message:
        return message.split(marker, 1)[0] + marker + " (details omitted)"
    return message


def _short(text: str, limit: int = 120) -> str:
    cleaned = "".join(ch for ch in text if ch.isprintable())
    return cleaned[:limit]


# ----------------------------------------------------------------------------
# Presence (lstat only)
# ----------------------------------------------------------------------------

def _is_sensitive(name: str) -> bool:
    lowered = name.lower()
    return any(fnmatch.fnmatch(lowered, pattern) for pattern in SENSITIVE_PATTERNS)


def check_presence(side: str, root: Path, skill: str) -> dict:
    """Is the skill folder present and SKILL.md an ordinary file? Reads no contents."""
    name = f"presence.{side}"
    miss_kind = "error" if side == "source" else "invalid"
    directory = root / skill
    try:
        if vs.is_link(directory):
            return _fail(name, f"{skill} is a symbolic link or junction; it was rejected and not read",
                         kind="invalid", skill=skill)
        info = os.lstat(directory)
    except FileNotFoundError:
        return _fail(name, f"folder {skill} not found in the {side} root", kind=miss_kind, skill=skill)
    except OSError as exc:
        return _fail(name, f"cannot access folder {skill} ({exc.__class__.__name__})", kind="error", skill=skill)
    if not stat_module.S_ISDIR(info.st_mode):
        return _fail(name, f"{skill} is not a directory", kind="invalid", skill=skill)
    skill_file = directory / SKILL_FILE
    try:
        if vs.is_link(skill_file):
            return _fail(name, f"{skill}/{SKILL_FILE} is a symbolic link or junction; rejected",
                         kind="invalid", skill=skill)
        file_info = os.lstat(skill_file)
    except FileNotFoundError:
        return _fail(name, f"{skill}/{SKILL_FILE} is missing", kind=miss_kind, skill=skill)
    except OSError as exc:
        return _fail(name, f"cannot access {skill}/{SKILL_FILE} ({exc.__class__.__name__})", kind="error", skill=skill)
    if not stat_module.S_ISREG(file_info.st_mode):
        return _fail(name, f"{skill}/{SKILL_FILE} is not an ordinary file", kind="invalid", skill=skill)
    return make_check(name, "pass", f"{skill} and {SKILL_FILE} are present", skill=skill)


# ----------------------------------------------------------------------------
# Path pre-inspection: no file is opened, no rejected directory is listed
# ----------------------------------------------------------------------------

def inspect_tree(skill_dir: Path) -> dict:
    """Walk a skill tree using directory listings and lstat only.

    Returns {"files", "links", "sensitive", "errors"} with relative POSIX paths.
    Each segment is judged by name before anything else, directories included:
    a sensitive name or a link is recorded and neither opened nor descended into.
    Only ordinary, non-sensitive files appear in ``files``.
    """
    files: list[str] = []
    links: list[str] = []
    sensitive: list[str] = []
    errors: list[str] = []
    pending = [skill_dir]
    seen = 0
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as iterator:
                entries = sorted(iterator, key=lambda e: e.name)
        except OSError as exc:
            rel = Path(current).relative_to(skill_dir).as_posix()
            errors.append(f"{rel if rel != '.' else '(skill root)'}: cannot list directory ({exc.__class__.__name__})")
            continue
        for entry in entries:
            seen += 1
            path = Path(entry.path)
            rel = path.relative_to(skill_dir).as_posix()
            if seen > MAX_ENTRIES:
                errors.append(f"{rel}: inspection stopped after {MAX_ENTRIES} entries")
                return _tree(files, links, sensitive, errors)
            if _is_sensitive(entry.name):  # a name test only; applies to files and directories
                sensitive.append(rel)
                continue
            if vs.is_link(path):
                links.append(rel)
                continue
            try:
                info = os.lstat(path)
            except OSError as exc:
                errors.append(f"{rel}: cannot stat ({exc.__class__.__name__})")
                continue
            if stat_module.S_ISDIR(info.st_mode):
                pending.append(path)
            elif stat_module.S_ISREG(info.st_mode):
                if info.st_size > MAX_FILE_BYTES:
                    errors.append(f"{rel}: larger than {MAX_FILE_BYTES} bytes; not hashed")
                else:
                    files.append(rel)
            else:
                errors.append(f"{rel}: unsupported file type")
    return _tree(files, links, sensitive, errors)


def _tree(files, links, sensitive, errors) -> dict:
    return {"files": sorted(files), "links": sorted(links), "sensitive": sorted(sensitive), "errors": sorted(errors)}


def check_inspection(side: str, directory: Path, skill: str) -> tuple[dict, dict | None]:
    """Run the pre-inspection. The tree is returned only when it is clean."""
    name = f"inspection.{side}"
    tree = inspect_tree(directory)
    details = {"files": len(tree["files"]), "links": tree["links"], "sensitive": tree["sensitive"],
               "errors": tree["errors"]}
    if tree["errors"]:
        return _fail(name, "the path pre-inspection could not complete; nothing was validated or hashed",
                     kind="error", skill=skill, details=details), None
    if tree["links"] or tree["sensitive"]:
        return _fail(name, "links or sensitive names were found; they were not read and the tree is rejected",
                     kind="invalid", skill=skill, details=details), None
    if not tree["files"]:
        return _fail(name, "the tree has no ordinary files; an empty inventory is never treated as equal",
                     kind="error", skill=skill, details=details), None
    return make_check(name, "pass", f"{len(tree['files'])} ordinary files, no links or sensitive names",
                      skill=skill, details=details), tree


def hash_files(skill_dir: Path, rels: list[str]) -> dict:
    """SHA-256 of the files listed by a clean pre-inspection. Nothing else is opened."""
    hashes: dict[str, str] = {}
    errors: list[str] = []
    for rel in rels:
        path = skill_dir / rel
        if vs.is_link(path):  # re-check right before opening
            errors.append(f"{rel}: became a link after the pre-inspection; not read")
            continue
        try:
            digest = hashlib.sha256()
            with open(path, "rb") as handle:
                for chunk in iter(lambda: handle.read(65536), b""):
                    digest.update(chunk)
            hashes[rel] = digest.hexdigest()
        except OSError as exc:
            errors.append(f"{rel}: cannot read ({exc.__class__.__name__})")
    return {"hashes": hashes, "errors": errors}


def check_structure(side: str, directory: Path, skill: str, inspection: dict) -> dict:
    """Run the shared validator only on a tree whose pre-inspection was clean."""
    name = f"structure.{side}"
    if inspection["status"] == "skipped":
        return make_check(name, "skipped", f"{side} skill not available", skill=skill)
    if inspection["status"] != "pass":
        cause = "incomplete" if inspection["kind"] == "error" else "rejected"
        return make_check(name, "skipped",
                          f"validation skipped: the {side} tree was {cause} by the path pre-inspection "
                          f"(see {inspection['name']})", skill=skill,
                          details={"skipped_because": f"inspection_{cause}"})
    try:
        result = vs.validate_skill(directory)
    except Exception as exc:  # the validator promises not to raise; never turn this into a pass
        return _fail(name, f"the validator failed unexpectedly ({exc.__class__.__name__})", kind="error", skill=skill)
    errors = [_sanitize_message(m) for m in result.errors]
    details = {"errors": errors, "warnings": [_sanitize_message(m) for m in result.warnings]}
    if errors:
        return _fail(name, f"{len(errors)} structural error(s) from validate_skills", kind="invalid",
                     skill=skill, details=details)
    return make_check(name, "pass", "structure valid according to validate_skills", skill=skill, details=details)


def check_inventory(source_dir: Path, installed_dir: Path, source_tree: dict | None,
                    installed_tree: dict | None, skill: str) -> dict:
    name = "inventory.compare"
    if source_tree is None or installed_tree is None:
        return make_check(name, "skipped", "needs a clean path pre-inspection of both the source and the installed tree",
                          skill=skill)
    src = hash_files(source_dir, source_tree["files"])
    ins = hash_files(installed_dir, installed_tree["files"])
    if src["errors"] or ins["errors"]:
        return _fail(name, "the inventory could not be read completely; no equality is claimed", kind="error",
                     skill=skill, details={"source_errors": src["errors"], "installed_errors": ins["errors"]})
    if not src["hashes"] or not ins["hashes"]:
        return _fail(name, "an inventory is empty; empty inventories are never treated as equal", kind="error",
                     skill=skill)
    missing = sorted(set(src["hashes"]) - set(ins["hashes"]))
    extra = sorted(set(ins["hashes"]) - set(src["hashes"]))
    different = sorted(p for p in set(src["hashes"]) & set(ins["hashes"]) if src["hashes"][p] != ins["hashes"][p])
    files = []
    for rel in sorted(set(src["hashes"]) | set(ins["hashes"])):
        if rel in missing:
            state = "missing"
        elif rel in extra:
            state = "extra"
        elif rel in different:
            state = "different"
        else:
            state = "same"
        files.append({"path": rel, "state": state,
                      "source_sha256": src["hashes"].get(rel), "installed_sha256": ins["hashes"].get(rel)})
    details = {"missing": missing, "extra": extra, "different": different,
               "source_files": len(src["hashes"]), "installed_files": len(ins["hashes"]), "files": files}
    if missing or extra or different:
        return _fail(name, f"{len(missing)} missing, {len(extra)} extra, {len(different)} different",
                     kind="invalid", skill=skill, details=details)
    return make_check(name, "pass", f"{len(src['hashes'])} files identical (SHA-256)", skill=skill, details=details)


# ----------------------------------------------------------------------------
# Agents (optional, explicit inventory, one file each)
# ----------------------------------------------------------------------------

def _agent_scope(name: str) -> str:
    return "agent:" + name[:-3] if name.endswith(".md") else "agent:" + name


def check_agent_presence(side: str, root: Path, name: str) -> dict:
    """Is the agent file present and an ordinary file? lstat only: nothing is read, nothing is listed."""
    check = f"presence.{side}"
    scope = _agent_scope(name)
    miss_kind = "error" if side == "source" else "invalid"
    path = root / name
    try:
        if vs.is_link(path):
            return _fail(check, f"{name} is a symbolic link or junction; it was rejected and not read",
                         kind="invalid", scope=scope)
        info = os.lstat(path)
    except FileNotFoundError:
        return _fail(check, f"{name} is not present in the {side} agents folder", kind=miss_kind, scope=scope)
    except OSError as exc:
        return _fail(check, f"cannot access {name} ({exc.__class__.__name__})", kind="error", scope=scope)
    if not stat_module.S_ISREG(info.st_mode):
        return _fail(check, f"{name} is not an ordinary file", kind="invalid", scope=scope)
    if info.st_size > MAX_FILE_BYTES:
        return _fail(check, f"{name} is larger than {MAX_FILE_BYTES} bytes; not read", kind="error", scope=scope)
    return make_check(check, "pass", f"{name} is present", scope=scope)


def check_agent_structure(side: str, root: Path, name: str, presence: dict) -> dict:
    """Frontmatter and documented fields through the shared validator. Structure only: no behavior claim."""
    check = f"structure.{side}"
    scope = _agent_scope(name)
    if presence["status"] != "pass":
        return make_check(check, "skipped", f"validation skipped: {name} is not available (see {presence['name']})",
                          scope=scope)
    try:
        result = vs.validate_agent(root / name)
    except Exception as exc:  # the validator promises not to raise; never turn this into a pass
        return _fail(check, f"the validator failed unexpectedly ({exc.__class__.__name__})", kind="error", scope=scope)
    errors = [_sanitize_message(m) for m in result.errors]
    details = {"errors": errors, "warnings": [_sanitize_message(m) for m in result.warnings]}
    if errors:
        return _fail(check, f"{len(errors)} structural error(s) from validate_skills (agent)", kind="invalid",
                     scope=scope, details=details)
    return make_check(check, "pass", "structure and fields valid according to validate_skills (structure only)",
                      scope=scope, details=details)


def check_agent_inventory(source_root: Path, installed_root: Path, name: str, src_presence: dict,
                          ins_presence: dict) -> dict:
    check = "inventory.compare"
    scope = _agent_scope(name)
    if src_presence["status"] != "pass" or ins_presence["status"] != "pass":
        return make_check(check, "skipped", "needs the file present on both sides", scope=scope)
    src = hash_files(source_root, [name])
    ins = hash_files(installed_root, [name])
    if src["errors"] or ins["errors"]:
        return _fail(check, "the file could not be read; no equality is claimed", kind="error", scope=scope,
                     details={"source_errors": src["errors"], "installed_errors": ins["errors"]})
    same = src["hashes"].get(name) == ins["hashes"].get(name)
    details = {"source_sha256": src["hashes"].get(name), "installed_sha256": ins["hashes"].get(name)}
    if not same:
        return _fail(check, "different (SHA-256)", kind="invalid", scope=scope, details=details)
    return make_check(check, "pass", "identical (SHA-256)", scope=scope, details=details)


def agent_checks(source_root: Path | None, installed_root: Path) -> list[dict]:
    """Presence, structure and (with a source) hash comparison of the seven agents. Nothing else is touched."""
    checks: list[dict] = []
    installed = _root_check("agents-installed", installed_root)
    checks.append(installed)
    source = None
    if source_root is not None:
        source = _root_check("agents-source", source_root)
        if source["status"] == "pass" and installed["status"] == "pass" and _same_directory(source_root, installed_root):
            source = _fail("root.agents-source", "the agents source folder is the same directory as the installed one; "
                           "comparing a folder with itself proves nothing, so no comparison was made",
                           kind="error", scope="roots")
        checks.append(source)
    for name in AGENT_FILES:
        scope = _agent_scope(name)
        if installed["status"] == "pass":
            ins_presence = check_agent_presence("installed", installed_root, name)
        else:
            ins_presence = make_check("presence.installed", "skipped", "installed agents folder unavailable", scope=scope)
        ins_structure = check_agent_structure("installed", installed_root, name, ins_presence)
        if source_root is None:
            checks.extend([ins_presence, ins_structure,
                           make_check("inventory.compare", "not_applicable",
                                      "not compared: no agents source folder was provided, so this run says nothing "
                                      "about equality with any source", scope=scope)])
            continue
        if source["status"] == "pass":
            src_presence = check_agent_presence("source", source_root, name)
        else:
            src_presence = make_check("presence.source", "skipped", "agents source folder unavailable", scope=scope)
        src_structure = check_agent_structure("source", source_root, name, src_presence)
        checks.extend([src_presence, ins_presence, src_structure, ins_structure,
                       check_agent_inventory(source_root, installed_root, name, src_presence, ins_presence)])
    return checks


# ----------------------------------------------------------------------------
# External tools
# ----------------------------------------------------------------------------

def python_check() -> dict:
    version = platform.python_version()
    return make_check("python", "pass", f"Python {version} ({platform.python_implementation()})",
                      scope="tool:python", required=False,
                      details={"version": version, "implementation": platform.python_implementation()})


DEFAULT_PATHEXT = ".COM;.EXE;.BAT;.CMD"


def _is_absolute_entry(entry: str, windows: bool) -> bool:
    """A PATH entry is admitted only if it names its own location: a drive and a root on Windows (``C:\\x``, a UNC share),
    a leading ``/`` elsewhere. Empty, ``.``, ``bin``, ``\\x`` (no drive) and ``C:x`` (drive-relative) are all relative."""
    if windows:
        pure = PureWindowsPath(entry)
        return bool(pure.drive) and bool(pure.root)
    return PurePosixPath(entry).is_absolute()


def _same_place(first: str, second: str) -> bool:
    """Lexical comparison only (no file system, no symbolic links followed)."""
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def search_path(executable: str, *, path_env: str | None = None, pathext: str | None = None,
                windows: bool | None = None, cwd: str | None = None) -> dict:
    """Find ``executable`` in the ABSOLUTE entries of PATH, in order, and nowhere else.

    This replaces ``shutil.which`` on purpose: on Windows (Python up to 3.11 at least) ``shutil.which`` puts the current
    directory first, so a ``git.cmd`` or ``agent-browser.cmd`` planted in the project folder would be chosen, and then run by
    ``--probe-tools``. Here the current directory is never added; empty and relative PATH entries are skipped and reported;
    an absolute entry that IS the working directory is skipped too (the project folder is not a tool folder). The order of the
    admitted entries is kept, and on Windows each is tried with the extensions of PATHEXT in their order (a name that already
    ends in one of them is tried as written first, like ``shutil.which``). Nothing is executed and nothing is opened, only
    tested for existence. Returns {"found", "searched", "omitted": [{"entry", "reason", ...}], "candidates"}."""
    windows = (os.name == "nt") if windows is None else windows
    raw_path = os.environ.get("PATH", "") if path_env is None else path_env
    try:
        cwd = os.getcwd() if cwd is None else cwd
    except OSError:
        cwd = None
    result = {"found": None, "searched": 0, "omitted": [], "candidates": []}
    if not executable or executable in (".", "..") or any(ch in executable for ch in "/\\") or (windows and ":" in executable):
        result["omitted"].append({"entry": executable, "reason": "relative-candidate"})
        return result
    if windows:
        raw_exts = os.environ.get("PATHEXT", DEFAULT_PATHEXT) if pathext is None else pathext
        exts = [e for e in raw_exts.split(";")
                if e.startswith(".") and len(e) > 1 and not any(ch in e for ch in "/\\:")] or DEFAULT_PATHEXT.split(";")
        names = [executable] if any(executable.lower().endswith(e.lower()) for e in exts) else []
        names += [executable + e for e in exts]
        names = list(dict.fromkeys(names))
    else:
        names = [executable]
    result["candidates"] = names

    def usable(directory: str, name: str) -> str | None:
        full = os.path.join(directory, name)
        return full if os.path.isfile(full) and os.access(full, os.X_OK) else None

    for entry in raw_path.split(os.pathsep):
        entry = entry.strip()
        if len(entry) >= 2 and entry[0] == entry[-1] == '"':
            entry = entry[1:-1]
        if not entry:
            result["omitted"].append({"entry": "", "reason": "empty"})
            continue
        if not _is_absolute_entry(entry, windows):
            result["omitted"].append({"entry": entry, "reason": "relative"})
            continue
        if cwd is not None and _same_place(entry, cwd):
            hit = next((n for n in names if usable(entry, n)), None)
            result["omitted"].append({"entry": entry, "reason": "working-directory"} | ({"candidate": hit} if hit else {}))
            continue
        result["searched"] += 1
        for name in names:
            full = usable(entry, name)
            if full:
                result["found"] = full
                break
        if result["found"]:
            break
    if cwd is not None:   # informational: a candidate the implicit current directory WOULD have offered
        hit = next((n for n in names if usable(cwd, n)), None)
        if hit and not any(o["reason"] == "working-directory" for o in result["omitted"]):
            result["omitted"].append({"entry": "(current directory)", "reason": "current-directory-not-searched", "candidate": hit})
    return result


def _omitted_summary(omitted: list) -> str:
    if not omitted:
        return ""
    wording = {"empty": "empty", "relative": "relative", "working-directory": "the working directory",
               "current-directory-not-searched": "a candidate in the current directory (never searched)",
               "relative-candidate": "a relative candidate name"}
    counts: dict[str, int] = {}
    for item in omitted:
        counts[item["reason"]] = counts.get(item["reason"], 0) + 1
    return "; omitted: " + ", ".join(f"{n} {wording.get(reason, reason)} PATH entr{'y' if n == 1 else 'ies'}"
                                      if reason in ("empty", "relative") else wording.get(reason, reason)
                                      for reason, n in counts.items())


def detect_tool(label: str, executable: str, which=None) -> dict:
    """Detection only: nothing is executed. ``which`` is an injected lookup (tests); without it ``search_path`` is used."""
    scope = f"tool:{label}"
    if which is not None:
        found, search = which(executable), None
    else:
        search = search_path(executable)
        found = search["found"]
    omitted = search["omitted"] if search else []
    extra = {"omitted": omitted, "absolute_entries_searched": search["searched"]} if search else {}
    if not found:
        return make_check("detect", "skipped",
                          f"{label} not found on PATH (absolute entries only; the current directory is never searched)"
                          f"{_omitted_summary(omitted)}; {TOOL_IMPACT[label]}",
                          scope=scope, required=False, details={"found": False, "path": None, **extra})
    return make_check("detect", "pass", f"{label} found on PATH (detection only, not executed){_omitted_summary(omitted)}",
                      scope=scope, required=False, details={"found": True, "path": found, **extra})


def _runnable(path: str, windows: bool | None = None) -> tuple[list[str] | None, str | None]:
    """Return (argv, None) if it can be run without a shell, or (None, reason).

    The arguments are the constant ``--version``; only the executable path comes
    from PATH. A .cmd/.bat wrapper is run directly (no shell string is built)
    and only when its path has no character that cmd.exe would interpret.
    """
    argv_tail = ["--version"]
    suffix = Path(path).suffix.lower()
    if (os.name == "nt") if windows is None else windows:
        if suffix in (".exe", ".com"):
            return [path, *argv_tail], None
        if suffix in (".cmd", ".bat"):
            if any(ch in UNSAFE_CMD_CHARS for ch in path):
                return None, "the wrapper path contains characters that cmd.exe would interpret; not run"
            return [path, *argv_tail], None
        return None, f"cannot run a '{suffix or 'no-extension'}' wrapper safely without a shell; not run"
    if os.access(path, os.X_OK):
        return [path, *argv_tail], None
    return None, "the file is not executable; not run"


def probe_tool(label: str, detect: dict, runner, windows: bool | None = None) -> dict:
    scope = f"tool:{label}"
    if not detect["details"].get("found"):
        return make_check("version", "skipped", f"{label} not found; nothing to probe",
                          scope=scope, required=False)
    path = detect["details"]["path"]
    try:
        in_working_dir = _same_place(os.path.dirname(path) or ".", os.getcwd())
    except OSError:
        in_working_dir = False
    if in_working_dir:
        return make_check("version", "skipped", "the file is in the working directory, which is never probed; not run",
                          scope=scope, required=False)
    argv, reason = _runnable(path, windows)
    if argv is None:
        return make_check("version", "skipped", reason, scope=scope, required=False)
    try:
        completed = runner(argv, shell=False, capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=PROBE_TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired:
        return make_check("version", "fail", f"--version did not finish within {PROBE_TIMEOUT_SECONDS} s",
                          kind="error", scope=scope, required=False)
    except (OSError, ValueError) as exc:
        return make_check("version", "fail", f"--version could not be started ({exc.__class__.__name__})",
                          kind="error", scope=scope, required=False)
    out = (completed.stdout or b"").decode("utf-8", errors="replace").strip()
    err = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
    line = _short((out or err).splitlines()[0]) if (out or err) else ""
    if completed.returncode != 0:
        return make_check("version", "fail", f"--version exited with code {completed.returncode}",
                          kind="error", scope=scope, required=False, details={"output": line})
    return make_check("version", "pass", f"reported: {line or '(no output)'} (not proof of compatibility)",
                      scope=scope, required=False, details={"reported_version": line})


# ----------------------------------------------------------------------------
# Orchestration
# ----------------------------------------------------------------------------

def _root_check(side: str, root: Path) -> dict:
    name = f"root.{side}"
    try:
        if vs.is_link(root):
            return _fail(name, f"the {side} root is a symbolic link or junction; rejected and not read",
                         kind="error", scope="roots")
        if not root.is_dir():
            hint = ("; pass --source-root with a real source folder, or use --installed-only to check the "
                    "installation by itself" if side == "source" else "")
            return _fail(name, f"the {side} root is not an existing directory{hint}", kind="error", scope="roots")
    except OSError as exc:
        return _fail(name, f"cannot access the {side} root ({exc.__class__.__name__})", kind="error", scope="roots")
    return make_check(name, "pass", f"the {side} root is a directory", scope="roots")


def _same_directory(first: Path, second: Path) -> bool:
    """True if both paths are the same directory (by identity when both exist, else by name)."""
    try:
        return os.path.samefile(first, second)
    except OSError:
        return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def _side_checks(side: str, root: Path, root_ok: bool, skill: str) -> tuple[list[dict], dict | None]:
    """presence, pre-inspection and structure of one side, in that order."""
    directory = root / skill
    if not root_ok:
        presence = make_check(f"presence.{side}", "skipped", f"{side} root unavailable", skill=skill)
    else:
        presence = check_presence(side, root, skill)
    if presence["status"] == "pass":
        inspection, tree = check_inspection(side, directory, skill)
    else:
        inspection, tree = make_check(f"inspection.{side}", "skipped", f"{side} skill not available", skill=skill), None
    structure = check_structure(side, directory, skill, inspection)
    return [presence, inspection, structure], tree


def diagnose(source_root: Path | None, installed_root: Path, probe_tools: bool = False,
             which=None, runner=None, windows: bool | None = None,
             agents_installed_root: Path | None = None, agents_source_root: Path | None = None) -> dict:
    """source_root None means installed-only mode: no comparison and no integrity claim.

    The agents folders are optional and explicit; they are never derived from the skills roots. Without
    agents_installed_root nothing about agents is checked and the report is the one of earlier versions.
    """
    runner = runner or subprocess.run
    installed_root = Path(os.path.abspath(installed_root))
    source_root = None if source_root is None else Path(os.path.abspath(source_root))
    checks: list[dict] = []

    if vs is None:
        checks.append(_fail("validator", f"PyYAML (needed by validate_skills.py) or validate_skills.py itself cannot "
                            f"be imported ({VALIDATOR_ERROR}); the diagnostic is incomplete. Install PyYAML "
                            "yourself (for example `pip install PyYAML`); this tool never installs it",
                            kind="error", scope="environment"))
    elif source_root is None:
        checks.append(make_check("validator", "pass", "validate_skills.py is available", scope="environment"))
        root = _root_check("installed", installed_root)
        checks.append(root)
        for skill in SKILLS:
            ins_checks, _tree = _side_checks("installed", installed_root, root["status"] == "pass", skill)
            checks.extend(ins_checks)
            checks.append(make_check("inventory.compare", "not_applicable",
                                     "not compared: no source root was provided, so this run says nothing about "
                                     "equality with any source (use --source-root for that)", skill=skill))
    else:
        checks.append(make_check("validator", "pass", "validate_skills.py is available", scope="environment"))
        roots = [_root_check("source", source_root), _root_check("installed", installed_root)]
        if roots[0]["status"] == "pass" and roots[1]["status"] == "pass" and _same_directory(source_root, installed_root):
            roots[0] = _fail("root.source", "the source root is the same directory as the installed root; comparing a "
                             "tree with itself proves nothing, so no comparison was made", kind="error", scope="roots")
        checks.extend(roots)
        source_ok, installed_ok = roots[0]["status"] == "pass", roots[1]["status"] == "pass"
        for skill in SKILLS:
            src_checks, src_tree = _side_checks("source", source_root, source_ok, skill)
            ins_checks, ins_tree = _side_checks("installed", installed_root, installed_ok, skill)
            checks.extend([src_checks[0], ins_checks[0], src_checks[1], ins_checks[1], src_checks[2], ins_checks[2]])
            checks.append(check_inventory(source_root / skill, installed_root / skill, src_tree, ins_tree, skill))

    agents_requested = agents_installed_root is not None and vs is not None
    agents_source = None
    if agents_requested:
        agents_installed_root = Path(os.path.abspath(agents_installed_root))
        if source_root is not None and agents_source_root is not None:
            agents_source = Path(os.path.abspath(agents_source_root))
        checks.extend(agent_checks(agents_source, agents_installed_root))

    checks.append(python_check())
    for label, executable in TOOLS:
        detect = detect_tool(label, executable, which)
        checks.append(detect)
        if probe_tools:
            checks.append(probe_tool(label, detect, runner, windows))
        else:
            checks.append(make_check("version", "skipped", "not requested (use --probe-tools)",
                                     scope=f"tool:{label}", required=False))

    return finalize(checks, source_root, installed_root, agents_installed_root if agents_requested else None,
                    agents_source)


def finalize(checks: list[dict], source_root: Path | None, installed_root: Path,
             agents_installed_root: Path | None = None, agents_source_root: Path | None = None) -> dict:
    mode = "installed" if source_root is None else "compare"
    required_fails = [c for c in checks if c["required"] and c["status"] == "fail"]
    errors = [c for c in required_fails if c["kind"] == "error"]
    invalid = [c for c in required_fails if c["kind"] == "invalid"]
    # What a pass must contain: every skill compared (compare mode) or structurally validated (installed mode).
    guard_name = "inventory.compare" if mode == "compare" else "structure.installed"
    guarded = [c for c in checks if c["name"] == guard_name and c["skill"]]
    incomplete_pass = not required_fails and (len(guarded) != len(SKILLS) or any(c["status"] != "pass" for c in guarded))
    agents_compared = agents_installed_root is not None and agents_source_root is not None
    if agents_installed_root is not None:
        agent_guard = "inventory.compare" if agents_compared else "structure.installed"
        guarded_agents = [c for c in checks if c["name"] == agent_guard and c["scope"].startswith("agent:")]
        incomplete_pass = incomplete_pass or (not required_fails and (
            len(guarded_agents) != len(AGENT_FILES) or any(c["status"] != "pass" for c in guarded_agents)))
    if errors or incomplete_pass:
        code, result = EXIT_INCOMPLETE, "incomplete"
    elif invalid:
        code, result = EXIT_INVALID, "fail"
    else:
        code, result = EXIT_OK, "pass"
    counts = {s: sum(1 for c in checks if c["status"] == s) for s in ("pass", "fail", "skipped", "not_applicable")}
    summary = dict(counts)
    summary.update({
        "total": len(checks),
        "required_failures_invalid": len(invalid),
        "required_failures_error": len(errors) + (1 if incomplete_pass else 0),
        "optional_failures": sum(1 for c in checks if not c["required"] and c["status"] == "fail"),
    })
    report = {
        "schema_version": SCHEMA_VERSION,
        "tool": "pmc-doctor",
        "result": result,
        "exit_code": code,
        "mode": mode,
        # True only when a source root was compared and everything matched; installed-only never verifies integrity.
        # When agents were requested, their files must have been compared with a source too.
        "integrity_verified": mode == "compare" and result == "pass"
                              and (agents_installed_root is None or agents_compared),
        "roots": {"source": None if source_root is None else str(source_root), "installed": str(installed_root)},
        "skills": list(SKILLS),
        "summary": summary,
        "checks": checks,
        "disclaimer": DISCLAIMER,
    }
    if agents_installed_root is not None:
        report["agents"] = {"files": list(AGENT_FILES), "compared": agents_compared,
                            "roots": {"source": None if agents_source_root is None else str(agents_source_root),
                                      "installed": str(agents_installed_root)}}
    return report


# ----------------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------------

def render_json(report: dict) -> str:
    return json.dumps(report, indent=2, ensure_ascii=True, sort_keys=False) + "\n"


def render_text(report: dict) -> str:
    lines = [
        f"PMC doctor (schema {report['schema_version']})",
        f"mode:      {report['mode']}" + ("" if report["mode"] == "compare" else
                                         " (no source given: integrity is NOT verified)"),
        f"source:    {report['roots']['source'] or '(none)'}",
        f"installed: {report['roots']['installed']}",
        "",
    ]
    for check in report["checks"]:
        status = check["status"].upper()
        kind = f" [{check['kind']}]" if check["kind"] else ""
        optional = "" if check["required"] else " (optional)"
        lines.append(f"{status}{kind}{optional} {check['id']}: {check['reason']}")
        details = check["details"]
        for label in ("missing", "extra", "different"):
            for rel in details.get(label, []) or []:
                lines.append(f"    {label}: {rel}")
        for label in ("links", "sensitive", "source_errors", "installed_errors", "errors"):
            for item in details.get(label, []) or []:
                lines.append(f"    {label}: {item}")
    s = report["summary"]
    lines += [
        "",
        f"Checks: {s['total']} ({s['pass']} pass, {s['fail']} fail, {s['skipped']} skipped, "
        f"{s['not_applicable']} not_applicable)",
        f"Result: {report['result'].upper()} (exit {report['exit_code']})"
        + ("" if report["mode"] == "compare" else " - structure of the installed collection only; integrity NOT verified"),
        report["disclaimer"],
    ]
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    default_source = Path(__file__).resolve().parent.parent / "skills"
    parser = argparse.ArgumentParser(
        description="Read-only diagnostic of the PMC skills: source versus installed copies, and tool detection.",
        epilog="Exit codes: 0 required checks passed, 1 invalid installation or differences, "
               "2 invalid arguments or the diagnostic could not complete (2 wins when both apply).",
    )
    parser.add_argument("--installed-root", required=True, type=Path,
                        help="directory that contains the installed skills (for example ~/.claude/skills)")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--source-root", type=Path, default=None,
                       help=f"compare mode: directory with the source skills (default: {default_source})")
    modes.add_argument("--installed-only", action="store_true",
                       help="check the installed collection by itself (no source, no integrity claim)")
    parser.add_argument("--agents-installed-root", type=Path, default=None,
                        help="optional and explicit: the folder with the installed agents (for example ~/.claude/agents). "
                             "Never derived from --installed-root. Only the seven PMC agent files are looked at")
    parser.add_argument("--agents-source-root", type=Path, default=None,
                        help="compare mode only: the folder with the source agents (default with "
                             "--agents-installed-root: the agents/ folder of this checkout)")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--probe-tools", action="store_true",
                        help="run only `--version` for Git and Agent Browser (no shell, short timeout)")
    parser.set_defaults(default_source=default_source, default_agents_source=default_source.parent / "agents")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)  # argparse exits with 2 on invalid arguments
    if args.agents_source_root is not None and args.agents_installed_root is None:
        parser.error("--agents-source-root needs --agents-installed-root")
    if args.agents_source_root is not None and args.installed_only:
        parser.error("--agents-source-root cannot be used with --installed-only (no source, no comparison)")
    if args.installed_only:
        source = None
    else:
        source = args.source_root if args.source_root is not None else args.default_source
    agents_source = None
    if args.agents_installed_root is not None and source is not None:
        agents_source = args.agents_source_root if args.agents_source_root is not None else args.default_agents_source
    report = diagnose(source, args.installed_root, probe_tools=args.probe_tools,
                      agents_installed_root=args.agents_installed_root, agents_source_root=agents_source)
    sys.stdout.write(render_json(report) if args.format == "json" else render_text(report))
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
