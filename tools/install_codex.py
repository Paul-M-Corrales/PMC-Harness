"""Project or personal Codex adapter installer; never touches Claude paths."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import codex_agents
import codex_skills
import doctor
import evidence
import validate_skills as vs

ROLES = tuple(name.removesuffix(".toml") for name in codex_agents.CODEX_FILES)
SKILLS = tuple(doctor.SKILLS) + ROLES
META = ".pmc-codex"


def metadata_root(root: Path, personal: bool = False) -> Path:
    return root / ".codex" / META if personal else root / META


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def owned_files(repo: Path) -> dict[str, bytes]:
    """Build one canonical, bounded inventory from PMC source, never from a target."""
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp) / "stage"
        codex_skills.prepare(repo / "skills", stage)
        files = {}
        for name in SKILLS:
            for path in (stage / name).rglob("*"):
                if path.is_file():
                    key = "skills/" + name + "/" + path.relative_to(stage / name).as_posix()
                    files[key] = path.read_bytes()
    for name in codex_agents.CODEX_FILES:
        path = repo / "codex" / "agents" / name
        if codex_agents.validate(path) or path.read_bytes() != codex_agents.render(repo / "agents" / name.replace(".toml", ".md")):
            raise ValueError(f"{name}: invalid or out of sync with the role source")
        files["agents/" + name] = path.read_bytes()
    return files


def destination(project: Path, key: str, personal: bool = False) -> Path:
    parts = key.split("/")
    if parts[0] == "skills" and parts[1] in SKILLS and len(parts) >= 3:
        return project / ".agents" / "skills" / Path(*parts[1:])
    if parts[0] == "agents" and len(parts) == 2 and parts[1] in codex_agents.CODEX_FILES:
        return project / ".codex" / "agents" / parts[1]
    raise ValueError(f"unmanaged path: {key}")


def safe_path(path: Path, project: Path) -> bool:
    """Reject links and junctions in an existing destination chain."""
    current = path
    while current != project.parent:
        if os.path.lexists(current) and vs.is_link(current):
            return False
        if current == project:
            break
        current = current.parent
    return True


def read_manifest(project: Path, personal: bool = False) -> dict[str, str]:
    path = metadata_root(project, personal) / "manifest.json"
    if not safe_path(path, project):
        raise ValueError("manifest path contains a link")
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format_version") != 1 or data.get("engine") != "codex" or not isinstance(data.get("files"), dict):
        raise ValueError("unsupported Codex manifest")
    for key, value in data["files"].items():
        destination(project, key)
        if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("invalid manifest hash")
    return data["files"]


def plan(project: Path, files: dict[str, bytes], personal: bool = False) -> dict:
    if evidence.ancestor_link_problem(project) or not project.is_dir() or vs.is_link(project):
        raise ValueError("project must be an ordinary existing directory")
    recorded = read_manifest(project, personal)
    rows = []
    for key, data in files.items():
        path = destination(project, key)
        if not safe_path(path, project):
            raise ValueError(f"{key}: destination contains a link")
        current = digest(path.read_bytes()) if path.exists() and path.is_file() else None
        if path.exists() and not path.is_file():
            raise ValueError(f"{key}: destination is not a file")
        wanted = digest(data)
        state = ("new" if current is None else "identical" if current == wanted else
                 "update" if current == recorded.get(key) else "CONFLICT")
        rows.append({"path": key, "state": state, "current": current, "wanted": wanted})
    return {"rows": rows, "recorded": recorded, "blocked": any(r["state"] == "CONFLICT" for r in rows)}


def apply(project: Path, files: dict[str, bytes], check: dict, personal: bool = False) -> str:
    if check["blocked"]:
        raise ValueError("conflicts block the entire installation")
    # Recheck immediately before writing; the backup record is prepared first.
    if plan(project, files, personal)["rows"] != check["rows"]:
        raise ValueError("destinations changed after preview")
    body = {"format_version": 1, "engine": "codex", "files": {key: digest(data) for key, data in files.items()}}
    manifest_bytes = (json.dumps(body, indent=2, sort_keys=True) + "\n").encode("utf-8")
    meta = metadata_root(project, personal)
    if not safe_path(meta, project):
        raise ValueError("metadata path contains a link")
    ident = uuid.uuid4().hex
    backup = meta / "backups" / ident
    backup.mkdir(parents=True, exist_ok=False)
    previous = meta / "manifest.json"
    if previous.exists():
        shutil.copyfile(previous, backup / "manifest.before.json")
    record = {"format_version": 1, "engine": "codex", "id": ident,
              "ops": [{"path": row["path"], "state": row["state"], "wanted": row["wanted"]}
                      for row in check["rows"] if row["state"] in ("new", "update")],
              "previous_manifest": previous.exists(), "installed_manifest_sha256": digest(manifest_bytes)}
    for row in check["rows"]:
        if row["state"] == "update":
            path = destination(project, row["path"])
            saved = backup / "files" / row["path"]
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, saved)
    (backup / "record.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    for row in check["rows"]:
        if row["state"] in ("new", "update"):
            path = destination(project, row["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            if not safe_path(path, project):
                raise ValueError(f"{row['path']}: destination changed to a link")
            path.write_bytes(files[row["path"]])
    previous.write_bytes(manifest_bytes)
    return ident


def recover(project: Path, ident: str, personal: bool = False) -> None:
    if evidence.ancestor_link_problem(project):
        raise ValueError("project path contains a link")
    if not ident or any(c not in "0123456789abcdef" for c in ident):
        raise ValueError("invalid backup id")
    backup = metadata_root(project, personal) / "backups" / ident
    record_path = backup / "record.json"
    if not safe_path(record_path, project):
        raise ValueError("backup path contains a link")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    if record.get("id") != ident or record.get("engine") != "codex" or record.get("format_version") != 1:
        raise ValueError("invalid backup record")
    manifest = metadata_root(project, personal) / "manifest.json"
    if (not safe_path(manifest, project) or not manifest.is_file() or
            digest(manifest.read_bytes()) != record.get("installed_manifest_sha256")):
        raise ValueError("manifest changed after install; recovery blocked")
    before = backup / "manifest.before.json"
    if record.get("previous_manifest") and (not safe_path(before, project) or not before.is_file()):
        raise ValueError("previous manifest backup is missing")
    actions = []
    for op in record["ops"]:
        if op.get("state") not in ("new", "update"):
            raise ValueError("invalid backup operation")
        path = destination(project, op["path"])
        if not safe_path(path, project) or not path.is_file() or digest(path.read_bytes()) != op["wanted"]:
            raise ValueError(f"{op['path']}: changed after install; recovery blocked")
        saved = backup / "files" / op["path"]
        if op["state"] == "update" and (not safe_path(saved, project) or not saved.is_file()):
            raise ValueError(f"{op['path']}: missing backup")
        actions.append((op["state"], path, saved))
    for state, path, saved in actions:
        if state == "new":
            path.unlink()
        else:
            shutil.copyfile(saved, path)
    if record["previous_manifest"]:
        shutil.copyfile(before, manifest)
    else:
        manifest.unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Preview, install or recover PMC's Codex adapter")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--project", type=Path, help="project root (existing behavior)")
    target.add_argument("--personal-home", type=Path, help="user home; installs under .agents and .codex")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--recover", metavar="BACKUP_ID")
    args = parser.parse_args(argv)
    project = (args.personal_home or args.project).absolute()
    personal = args.personal_home is not None
    repo = Path(__file__).resolve().parent.parent
    try:
        if args.recover:
            if args.apply:
                recover(project, args.recover, personal)
                print("recovered", args.recover)
            else:
                print("recovery requires --apply; inspect the backup first:", args.recover)
            return 0
        files = owned_files(repo)
        check = plan(project, files, personal)
        print(json.dumps({"engine": "codex", "scope": "personal" if personal else "project",
                          "project": str(project), "root": str(project),
                          "mode": "apply" if args.apply else "preview",
                          "summary": {s: sum(r["state"] == s for r in check["rows"]) for s in
                                      ("new", "identical", "update", "CONFLICT")},
                          "rows": [{"path": r["path"], "state": r["state"]} for r in check["rows"]]}, indent=2))
        if check["blocked"]:
            return 1
        if args.apply:
            print("backup_id:", apply(project, files, check, personal))
        return 0
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"blocked: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
