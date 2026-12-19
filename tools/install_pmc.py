#!/usr/bin/env python3
"""Preview or apply PMC's existing personal Claude and Codex installers."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
from pathlib import Path

import evidence
import install_codex
import install_skills


def claude_call(home: Path, *, apply: bool = False, missing_root: Path | None = None) -> tuple[int, dict]:
    skills = home / ".claude" / "skills"
    agents = home / ".claude" / "agents"
    if missing_root is not None:
        if not skills.is_dir():
            skills = missing_root / "skills"
            skills.mkdir(parents=True, exist_ok=True)
        if not agents.is_dir():
            agents = missing_root / "agents"
            agents.mkdir(parents=True, exist_ok=True)
    args = ["--target", str(skills), "--agents-target", str(agents), "--format", "json"]
    if apply:
        args.append("--apply")
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = install_skills.main(args)
    report = json.loads(output.getvalue())
    if missing_root is not None:
        report["target"] = str(home / ".claude" / "skills")
        if report.get("agents"):
            report["agents"]["target"] = str(home / ".claude" / "agents")
    return code, report


def validate_home(home: Path) -> None:
    if not home.is_dir() or evidence.ancestor_link_problem(home):
        raise ValueError("home must be an existing ordinary directory without linked ancestors")
    for path in (home / ".claude", home / ".agents", home / ".codex",
                 home / ".claude" / "skills", home / ".claude" / "agents",
                 home / ".agents" / "skills", home / ".codex" / "agents",
                 install_codex.metadata_root(home, True)):
        if not install_codex.safe_path(path, home):
            raise ValueError(f"destination contains a link: {path}")
        if path.exists() and not path.is_dir():
            raise ValueError(f"destination is not a directory: {path}")


def run(home: Path, engine: str, apply: bool = False) -> dict:
    validate_home(home)
    selected_claude = engine in ("claude", "both")
    selected_codex = engine in ("codex", "both")
    report: dict = {"home": str(home), "engine": engine, "mode": "apply" if apply else "preview"}
    with tempfile.TemporaryDirectory(prefix="pmc-personal-preview-") as temp:
        if selected_claude:
            code, preview = claude_call(home, missing_root=Path(temp))
            report["claude"] = {"exit_code": code, "result": preview.get("result"),
                                "skills": preview.get("summary"),
                                "agents": preview.get("agents", {}).get("summary"),
                                "missing_directories": [str(p) for p in
                                    (home / ".claude" / "skills", home / ".claude" / "agents") if not p.is_dir()],
                                "details": preview}
        files = None
        check = None
        if selected_codex:
            files = install_codex.owned_files(Path(__file__).resolve().parent.parent)
            check = install_codex.plan(home, files, personal=True)
            report["codex"] = {"blocked": check["blocked"],
                               "summary": {state: sum(row["state"] == state for row in check["rows"])
                                           for state in ("new", "identical", "update", "CONFLICT")},
                               "rows": [{"path": row["path"], "state": row["state"]}
                                        for row in check["rows"]]}
        if (selected_claude and code != 0) or (selected_codex and check["blocked"]):
            report["result"] = "blocked"
            return report
        if not apply:
            report["result"] = "ready"
            return report
        if selected_claude:
            for path in (home / ".claude" / "skills", home / ".claude" / "agents"):
                if not install_codex.safe_path(path, home):
                    raise ValueError(f"destination changed to a link: {path}")
                path.mkdir(parents=True, exist_ok=True)
            code, applied = claude_call(home, apply=True)
            report["claude"]["applied"] = applied
            if code != 0:
                report["result"] = "partial_failure"
                return report
        if selected_codex:
            current = install_codex.plan(home, files, personal=True)
            if current["blocked"] or current["rows"] != check["rows"]:
                report["result"] = "partial_failure" if selected_claude else "blocked"
                report["error"] = "Codex destinations changed after preview"
                return report
            try:
                report["codex"]["backup_id"] = install_codex.apply(home, files, current, personal=True)
            except (OSError, ValueError) as exc:
                report["result"] = "partial_failure" if selected_claude else "failed"
                report["error"] = str(exc)
                return report
        report["result"] = "installed"
        return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install PMC personally for Claude, Codex, or both")
    parser.add_argument("--engine", choices=("claude", "codex", "both"), required=True)
    parser.add_argument("--home", type=Path, default=Path.home(), help="personal home (override for testing)")
    parser.add_argument("--apply", action="store_true", help="apply after a fresh preflight; default is preview")
    args = parser.parse_args(argv)
    try:
        report = run(args.home.absolute(), args.engine, args.apply)
    except (OSError, ValueError) as exc:
        report = {"home": str(args.home.absolute()), "engine": args.engine,
                  "mode": "apply" if args.apply else "preview", "result": "blocked", "error": str(exc)}
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["result"] in ("ready", "installed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
