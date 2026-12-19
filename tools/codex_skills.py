"""Stage Codex-valid PMC skills from the unchanged canonical skills tree.

The stage is a new temporary directory, never an installation target. The existing
PMC installer then handles preview, conflicts, backups and recovery for Codex skills.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import tomllib
from pathlib import Path

import codex_agents
import doctor
import validate_skills as vs

CLAUDE_ONLY = {"compatibility", "disable-model-invocation"}
CODEX_FIELDS = {"name", "description", "license", "allowed-tools", "metadata"}
EXPLICIT_POLICY = b"policy:\n  allow_implicit_invocation: false\n"
ROLE_NOTE = (
    "\n## Codex compatibility mode\n\n"
    "This role is a skill for the current executor, not a spawned subagent. "
    "Use it only when the user or PMC explicitly requests this specialist. "
    "Perform the bounded role work in the current session, report the result to "
    "the PMC coordinator, and never claim an independent agent reviewed it. "
    "The parent session's permissions still apply.\n"
)
PMC_NOTE = (
    "\n## Codex specialist fallback\n\n"
    "When the client cannot select a named PMC subagent, use the matching "
    "sibling `pmc-*` specialization skill sequentially in this session. "
    "Keep the workflow's delegation criteria and acceptance checks. State that "
    "this was compatible single-agent execution, not native delegation.\n"
)


def render_skill(path: Path) -> tuple[bytes, bool]:
    result = vs.validate_skill(path)
    if result.errors:
        raise ValueError(f"{path.name}: " + "; ".join(result.errors))
    front, body = vs.split_frontmatter((path / "SKILL.md").read_text(encoding="utf-8"))
    data = vs.yaml.safe_load(front)
    if set(data) - (CODEX_FIELDS | CLAUDE_ONLY):
        raise ValueError(f"{path.name}: unsupported source frontmatter")
    explicit_only = data.pop("disable-model-invocation", False)
    data.pop("compatibility", None)
    if explicit_only not in (True, False):
        raise ValueError(f"{path.name}: invalid invocation policy")
    metadata = vs.yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000)
    if path.name == "pmc":
        body += PMC_NOTE
    return ("---\n" + metadata + "---\n" + body).encode("utf-8"), explicit_only


def prepare(source: Path, output: Path) -> None:
    """Create a new stage; refuse to overwrite an existing folder or any links."""
    if os.path.lexists(output):
        raise ValueError("staging output already exists")
    if vs.is_link(source) or not source.is_dir():
        raise ValueError("source is not an ordinary directory")
    rendered = {}
    for name in doctor.SKILLS:
        skill = source / name
        front, explicit = render_skill(skill)
        files = {"SKILL.md": front}
        for path in skill.rglob("*"):
            if vs.is_link(path):
                raise ValueError(f"{name}: link or junction in source")
            if path.is_file() and path.name != "SKILL.md":
                files[path.relative_to(skill).as_posix()] = path.read_bytes()
        if explicit:
            key = "agents/openai.yaml"
            if key in files:
                raise ValueError(f"{name}: Codex policy would overwrite source metadata")
            files[key] = EXPLICIT_POLICY
        rendered[name] = files
    role_root = source.parent / "agents"
    for name in codex_agents.CLAUDE_FILES:
        native = tomllib.loads(codex_agents.render(role_root / name).decode("utf-8"))
        role = native["name"]
        metadata = vs.yaml.safe_dump({"name": role, "description": native["description"]},
                                     allow_unicode=True, sort_keys=False, width=1000)
        body = native["developer_instructions"].rstrip() + ROLE_NOTE
        rendered[role] = {
            "SKILL.md": ("---\n" + metadata + "---\n\n# " + role + "\n\n" + body).encode("utf-8"),
            "agents/openai.yaml": EXPLICIT_POLICY,
        }
    output.mkdir(parents=True)
    for name, files in rendered.items():
        for rel, data in files.items():
            target = output / name / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare a new temporary Codex skills source for the PMC installer")
    parser.add_argument("--output", type=Path, required=True, help="new directory below the system temporary folder")
    args = parser.parse_args(argv)
    output = args.output.resolve(strict=False)
    temporary = Path(tempfile.gettempdir()).resolve()
    if os.path.commonpath((output, temporary)) != str(temporary) or output == temporary:
        print("output must be a new folder under the system temporary directory", file=sys.stderr)
        return 2
    try:
        prepare(Path(__file__).resolve().parent.parent / "skills", output)
    except (OSError, ValueError) as exc:
        print(f"cannot prepare Codex skills: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
