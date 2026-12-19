#!/usr/bin/env python3
"""Structural validator for Agent Skills directories.

Checks the SKILL.md frontmatter and local Markdown references of each skill
against the Agent Skills specification (https://agentskills.io/specification,
consulted 2026-11-05) plus a stricter project policy described below.

This is a structural check only. It does not certify that a skill works, is
good, or is safe, and it says nothing about how any model behaves with it.

Project policy (stricter than the specification, deliberately):
  * Unknown frontmatter fields are rejected. The specification defines six
    fields; the only extension accepted is Claude Code's documented
    ``disable-model-invocation`` (https://code.claude.com/docs/en/skills, read
    2026-11-06), whose value must be a boolean. Its meaning is the client's,
    not something this validator can check or enforce. Other platform
    extensions (other Claude Code fields, Codex's ``agents/openai.yaml``) stay
    out of scope for portable skills, and other clients may accept or reject
    ``disable-model-invocation`` differently: it is not verified for Codex.
  * ``name`` is limited to ASCII ``a-z``, ``0-9`` and ``-`` (the specification
    wording mentions unicode lowercase alphanumerics).
  * YAML duplicate keys are errors.

Link policy: a symbolic link or Windows junction anywhere in a skill (the skill
directory itself, SKILL.md, reference files or directories, any extension) is
an error. Links are detected with lstat before anything is opened, listed or
descended into, so their targets are not read. Markdown links are checked
lexically, without resolving through links. Other Windows reparse points (for
example OneDrive cloud placeholders) are not treated as links. This is a
best-effort check made at validation time: it is not isolation against a file
system that changes concurrently (a path can be swapped between the check and
the read), and it does not inspect ancestors of the directory you pass in.

Agents. ``--agents DIR`` also validates exactly the seven PMC agent files (validate_agents): frontmatter
syntax, the documented fields these definitions use, name equal to the file name, no delegation tool. It never
lists DIR and never reads another file in it. It is structural: it says nothing about behavior or security.
Link scope: DIR itself and each agent file are rejected when they are links. Like skills, the ancestors of DIR are not
inspected here (the installer, which writes, does inspect them).

Exit codes:
  0  every skill (and, with --agents, every inventoried agent file) passed (warnings may be printed)
  1  at least one validation error
  2  usage or I/O problem (path missing, no skills found)
"""
from __future__ import annotations

import argparse
import os
import re
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

import yaml

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2

ALLOWED_FIELDS = ("name", "description", "license", "compatibility", "metadata", "allowed-tools",
                  "disable-model-invocation")
NAME_MAX = 64
DESCRIPTION_MAX = 1024
COMPATIBILITY_MAX = 500
SKILL_FILE = "SKILL.md"
MAX_SKILL_FILE_BYTES = 1024 * 1024
RECOMMENDED_MAX_LINES = 500  # specification recommendation: warning only

_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_INLINE_LINK_RE = re.compile(r"\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
_REF_LINK_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s|$)", re.MULTILINE)
_INLINE_CODE_RE = re.compile(r"`+[^`\n]*`+")


@dataclass
class Result:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys."""


def _construct_unique_mapping(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False):
    seen = set()
    for key_node, _value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"duplicate key {key!r}",
                    key_node.start_mark,
                )
            seen.add(key)
        except TypeError:
            continue  # unhashable key: the base constructor reports it
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping)


def split_frontmatter(text: str) -> tuple[str, str]:
    """Return (frontmatter_text, body_text) or raise ValueError."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        raise ValueError("file must start with a '---' frontmatter delimiter on the first line")
    for index in range(1, len(lines)):
        if lines[index].rstrip() == "---":
            return "\n".join(lines[1:index]), "\n".join(lines[index + 1 :])
    raise ValueError("frontmatter is not closed by a second '---' line")


def _type_name(value: object) -> str:
    return type(value).__name__


def _link_reparse_tags(stat_module=stat) -> tuple[int, ...]:
    """Windows reparse tags that mean symlink or junction, only if the platform defines them.

    The constants do not exist on Linux/macOS. The result is an empty tuple
    there (never 0), so no ordinary file can be classified as a link by tag.
    """
    names = ("IO_REPARSE_TAG_SYMLINK", "IO_REPARSE_TAG_MOUNT_POINT")
    return tuple(getattr(stat_module, name) for name in names if hasattr(stat_module, name))


_LINK_REPARSE_TAGS = _link_reparse_tags()


def is_link(path: str | os.PathLike) -> bool:
    """True for a symbolic link or a Windows junction (mount point), judged by lstat.

    Only these two kinds are treated as links. Other Windows reparse points,
    such as OneDrive cloud placeholders, are ordinary files for this purpose.
    Nothing is read through the path.
    """
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    tag = getattr(info, "st_reparse_tag", None)  # only present on Windows
    return tag is not None and tag in _LINK_REPARSE_TAGS


def _link_error(label: str) -> str:
    return f"{label} is a symbolic link or junction; links are rejected and their targets are not read"


def _check_frontmatter(data: dict, dirname: str, result: Result, label: str) -> None:
    def err(message: str) -> None:
        result.errors.append(f"{label}: {message}")

    for key in data:
        if not isinstance(key, str):
            err(f"frontmatter key {key!r} is not a string (quote it if it is meant as text)")
    for key in data:
        if isinstance(key, str) and key not in ALLOWED_FIELDS:
            err(
                f"unknown frontmatter field '{key}'. Project policy for portable skills allows only: "
                + ", ".join(ALLOWED_FIELDS)
            )

    # name
    if "name" not in data:
        err("missing required field 'name'")
    else:
        name = data["name"]
        if not isinstance(name, str):
            err(f"'name' must be a string, got {_type_name(name)} (quote values such as no/yes/123)")
        elif not name:
            err("'name' must not be empty")
        else:
            if len(name) > NAME_MAX:
                err(f"'name' has {len(name)} characters; maximum is {NAME_MAX}")
            if not _NAME_RE.match(name):
                err(
                    "'name' must use only lowercase a-z, 0-9 and single hyphens, "
                    "and must not start or end with a hyphen or contain '--'"
                )
            if name != dirname:
                err(f"'name' ({name!r}) must match the skill directory name ({dirname!r})")

    # description
    if "description" not in data:
        err("missing required field 'description'")
    else:
        description = data["description"]
        if not isinstance(description, str):
            err(f"'description' must be a string, got {_type_name(description)}")
        elif not description.strip():
            err("'description' must not be empty")
        elif len(description) > DESCRIPTION_MAX:
            err(f"'description' has {len(description)} characters; maximum is {DESCRIPTION_MAX}")

    # optional string fields
    if "license" in data:
        value = data["license"]
        if not isinstance(value, str) or not value.strip():
            err(f"'license' must be a non-empty string, got {_type_name(value)}")
    if "compatibility" in data:
        value = data["compatibility"]
        if not isinstance(value, str) or not value.strip():
            err(f"'compatibility' must be a non-empty string, got {_type_name(value)}")
        elif len(value) > COMPATIBILITY_MAX:
            err(f"'compatibility' has {len(value)} characters; maximum is {COMPATIBILITY_MAX}")
    if "allowed-tools" in data:
        value = data["allowed-tools"]
        if not isinstance(value, str) or not value.strip():
            err(
                "'allowed-tools' must be a non-empty space-separated string "
                f"(got {_type_name(value)}); the field is experimental in the specification"
            )
    if "disable-model-invocation" in data and not isinstance(data["disable-model-invocation"], bool):
        err(
            "'disable-model-invocation' must be a boolean (true or false), got "
            f"{_type_name(data['disable-model-invocation'])}; a quoted \"true\" is a string"
        )
    if "metadata" in data:
        value = data["metadata"]
        if not isinstance(value, dict):
            err(f"'metadata' must be a mapping of string keys to string values, got {_type_name(value)}")
        else:
            for meta_key, meta_value in value.items():
                if not isinstance(meta_key, str):
                    err(f"'metadata' key {meta_key!r} must be a string")
                if not isinstance(meta_value, str):
                    err(
                        f"'metadata' value for {meta_key!r} must be a string, got {_type_name(meta_value)} "
                        '(quote numbers and booleans, for example version: "1.0")'
                    )


def _strip_code(markdown: str) -> str:
    """Remove fenced code blocks and inline code spans before link extraction."""
    kept: list[str] = []
    fence: str | None = None
    for line in markdown.split("\n"):
        stripped = line.lstrip()
        if fence is None:
            if stripped.startswith("```") or stripped.startswith("~~~"):
                fence = stripped[:3]
                continue
            kept.append(_INLINE_CODE_RE.sub("", line))
        elif stripped.startswith(fence):
            fence = None
    return "\n".join(kept)


def _markdown_files(skill_dir: Path, result: Result) -> list[Path]:
    """List Markdown files under the skill, never following or reading links.

    Every symbolic link or junction found anywhere inside the skill (file or
    directory, any extension) is reported as an error and is neither opened nor
    descended into.
    """
    found: list[Path] = []
    pending = [skill_dir]
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as iterator:
                entries = sorted(iterator, key=lambda e: e.name)
        except OSError as exc:
            result.errors.append(f"{current.name}: cannot list directory ({exc.__class__.__name__}: {exc})")
            continue
        for entry in entries:
            path = Path(entry.path)
            rel = f"{skill_dir.name}/{path.relative_to(skill_dir).as_posix()}"
            if is_link(path):
                result.errors.append(_link_error(rel))
            elif entry.is_dir(follow_symlinks=False):
                pending.append(path)
            elif entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(".md"):
                found.append(path)
    return sorted(found)


def _check_links(skill_dir: Path, result: Result) -> None:
    for md_path in _markdown_files(skill_dir, result):
        label = f"{skill_dir.name}/{md_path.relative_to(skill_dir).as_posix()}"
        try:
            text = md_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            result.errors.append(f"{label}: cannot read Markdown file ({exc.__class__.__name__}: {exc})")
            continue
        stripped = _strip_code(text.replace("\r\n", "\n"))
        targets = _INLINE_LINK_RE.findall(stripped) + _REF_LINK_RE.findall(stripped)
        for raw in targets:
            _check_one_link(skill_dir, md_path, label, raw, result)


def _check_one_link(skill_dir: Path, md_path: Path, label: str, raw: str, result: Result) -> None:
    """Check one Markdown link lexically, without following links on the way."""
    target = raw.strip()
    if not target or target.startswith("#") or target.startswith("//"):
        return
    if _DRIVE_RE.match(target):
        result.errors.append(f"{label}: link '{raw}' is an absolute path outside the skill directory")
        return
    if _SCHEME_RE.match(target):
        return  # http:, https:, mailto: and similar are not checked (no network access)
    target = unquote(target.split("#", 1)[0].split("?", 1)[0])
    if not target:
        return
    if target.startswith(("/", "\\")) or "\x00" in target:
        result.errors.append(f"{label}: link '{raw}' is an absolute path outside the skill directory")
        return
    root = os.path.abspath(skill_dir)
    candidate = os.path.normpath(os.path.join(os.path.abspath(md_path.parent), target))
    try:
        inside = os.path.commonpath([os.path.normcase(root), os.path.normcase(candidate)]) == os.path.normcase(root)
    except ValueError:
        inside = False  # different drives
    if not inside:
        result.errors.append(f"{label}: link '{raw}' points outside the skill directory")
        return
    current = root
    for part in os.path.relpath(candidate, root).split(os.sep):
        if part in ("", "."):
            continue
        current = os.path.join(current, part)
        if is_link(current):
            result.errors.append(f"{label}: link '{raw}' passes through a symbolic link or junction")
            return
        if not os.path.lexists(current):
            result.errors.append(f"{label}: link '{raw}' points to a missing file")
            return


def validate_skill(skill_dir: Path) -> Result:
    """Validate one skill directory. Never raises for malformed input."""
    result = Result()
    dirname = skill_dir.name
    label = f"{dirname}/{SKILL_FILE}"
    if is_link(skill_dir):
        result.errors.append(f"{dirname}: {_link_error('the skill directory')}")
        return result
    if not skill_dir.is_dir():
        result.errors.append(f"{dirname}: not a directory")
        return result
    if SKILL_FILE not in os.listdir(skill_dir):
        result.errors.append(f"{dirname}: missing {SKILL_FILE} (the file name is case-sensitive)")
        return result
    skill_file = skill_dir / SKILL_FILE
    if is_link(skill_file):
        result.errors.append(f"{label}: {_link_error('SKILL.md')}")
        return result
    if not skill_file.is_file():
        result.errors.append(f"{label}: is not a regular file")
        return result
    try:
        size = skill_file.stat().st_size
        if size > MAX_SKILL_FILE_BYTES:
            result.errors.append(f"{label}: file is {size} bytes; refusing to parse more than {MAX_SKILL_FILE_BYTES}")
            return result
        text = skill_file.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        result.errors.append(f"{label}: file is not valid UTF-8")
        return result
    except OSError as exc:
        result.errors.append(f"{label}: cannot read file ({exc.__class__.__name__}: {exc})")
        return result

    try:
        front_text, body = split_frontmatter(text)
    except ValueError as exc:
        result.errors.append(f"{label}: {exc}")
        return result

    try:
        data = yaml.load(front_text, Loader=_UniqueKeyLoader)  # noqa: S506 - SafeLoader subclass
    except yaml.YAMLError as exc:
        detail = " ".join(str(exc).split())
        result.errors.append(f"{label}: invalid YAML frontmatter: {detail}")
        return result

    if data is None:
        result.errors.append(f"{label}: frontmatter is empty")
    elif not isinstance(data, dict):
        result.errors.append(f"{label}: frontmatter must be a YAML mapping, got {_type_name(data)}")
    else:
        _check_frontmatter(data, dirname, result, label)

    if not body.strip():
        result.errors.append(f"{label}: the body after the frontmatter is empty")
    total_lines = text.count("\n") + 1
    if total_lines > RECOMMENDED_MAX_LINES:
        result.warnings.append(
            f"{label}: {total_lines} lines; the specification recommends keeping SKILL.md under "
            f"{RECOMMENDED_MAX_LINES} lines (move detail to references/)"
        )

    _check_links(skill_dir, result)
    return result


def discover(paths: list[Path]) -> list[Path]:
    """Expand arguments into skill directories.

    A path that directly contains SKILL.md is one skill; any other directory is
    treated as a collection and each immediate subdirectory is a skill.
    """
    skills: list[Path] = []
    for path in paths:
        if is_link(path):
            raise OSError(f"refusing to follow a symbolic link or junction: {path}")
        if not path.is_dir():
            raise FileNotFoundError(f"not a directory: {path}")
        if SKILL_FILE in os.listdir(path):
            skills.append(path)
        else:
            # Links are kept in the list so validate_skill reports them (it never opens them).
            skills.extend(
                sorted(p for p in path.iterdir() if not p.name.startswith(".") and (is_link(p) or p.is_dir()))
            )
    return skills


# ----------------------------------------------------------------------------
# Native Claude Code agents (optional, explicit inventory)
# ----------------------------------------------------------------------------
#
# The seven PMC specialists. The list is deliberate: no pattern is expanded, and no other file of an
# agents folder is listed, opened or validated. The checks are structural: they say a definition parses
# and declares only the fields these definitions use. They say nothing about how a model behaves with it,
# whether the client discovers it, or whether it is secure.
AGENT_FILES = ("pmc-backend.md", "pmc-cybersecurity.md", "pmc-frontend.md", "pmc-marketing.md",
               "pmc-qa.md", "pmc-security.md", "pmc-ux-ui.md")
AGENT_FIELDS = ("name", "description", "tools", "disallowedTools", "model")
# Fields the client documents that PMC deliberately does not set; they are errors here, not an opinion on them.
AGENT_FIELDS_NOT_USED = ("permissionMode", "maxTurns", "skills", "mcpServers", "hooks", "memory", "background",
                         "effort", "isolation", "color", "initialPrompt")
AGENT_PREFIX = "pmc-"
MAX_AGENT_FILE_BYTES = 256 * 1024
_AGENT_TOOL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_:.*()\- ]*$")


def _tool_names(value: object) -> list[str] | None:
    """The tool names of a 'tools' / 'disallowedTools' value, or None if the value has the wrong type."""
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",")]
    elif isinstance(value, list) and all(isinstance(item, str) for item in value):
        items = [item.strip() for item in value]
    else:
        return None
    return items


def _agent_fields(data: dict, stem: str, result: Result, label: str) -> None:
    def err(message: str) -> None:
        result.errors.append(f"{label}: {message}")

    for key in data:
        if not isinstance(key, str):
            err(f"frontmatter key {key!r} is not a string")
        elif key in AGENT_FIELDS_NOT_USED:
            err(f"field '{key}' is documented by the client but PMC definitions do not set it "
                f"(allowed: {', '.join(AGENT_FIELDS)})")
        elif key not in AGENT_FIELDS:
            err(f"unknown frontmatter field '{key}' (allowed: {', '.join(AGENT_FIELDS)})")
    name = data.get("name")
    if "name" not in data:
        err("missing required field 'name'")
    elif not isinstance(name, str) or not _NAME_RE.match(name) or len(name) > NAME_MAX:
        err("'name' must be a string of lowercase a-z, 0-9 and single hyphens")
    else:
        if name != stem:
            err(f"'name' ({name!r}) must match the file name ({stem!r})")
        if not name.startswith(AGENT_PREFIX):
            err(f"'name' must start with '{AGENT_PREFIX}'")
    description = data.get("description")
    if "description" not in data:
        err("missing required field 'description'")
    elif not isinstance(description, str) or not description.strip():
        err("'description' must be a non-empty string")
    elif len(description) > DESCRIPTION_MAX:
        err(f"'description' has {len(description)} characters; maximum is {DESCRIPTION_MAX}")
    if "model" in data and (not isinstance(data["model"], str) or not data["model"].strip()):
        err("'model' must be a non-empty string")
    names: dict[str, list[str]] = {}
    for field_name in ("tools", "disallowedTools"):
        if field_name not in data:
            continue
        items = _tool_names(data[field_name])
        if items is None or not items or any(not item or not _AGENT_TOOL_RE.match(item) for item in items):
            err(f"'{field_name}' must be a comma-separated string or a list of tool names")
        else:
            names[field_name] = items
    if "tools" in names and "disallowedTools" in names:
        err("declare either an allowlist ('tools') or a denylist ('disallowedTools'), not both")

    def is_agent_tool(item: str) -> bool:
        return item == "Agent" or item.startswith("Agent(") or item == "Task" or item.startswith("Task(")

    if "tools" in names:
        if any(is_agent_tool(item) for item in names["tools"]):
            err("the allowlist includes the Agent tool; PMC specialists do not delegate")
    elif not any(is_agent_tool(item) and not item.endswith(")") for item in names.get("disallowedTools", [])):
        err("without an allowlist the definition must deny the Agent tool ('disallowedTools: Agent'); "
            "PMC specialists do not delegate")


def validate_agent(path: Path) -> Result:
    """Structural check of ONE agent file. Never lists the folder it is in; reads only this file."""
    result = Result()
    label = path.name
    if is_link(path):
        result.errors.append(f"{label}: {_link_error(label)}")
        return result
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        result.errors.append(f"{label}: file is missing")
        return result
    except OSError as exc:
        result.errors.append(f"{label}: cannot be inspected ({exc.__class__.__name__})")
        return result
    if not stat.S_ISREG(info.st_mode):
        result.errors.append(f"{label}: is not an ordinary file")
        return result
    if info.st_size > MAX_AGENT_FILE_BYTES:
        result.errors.append(f"{label}: file is {info.st_size} bytes; refusing to parse more than {MAX_AGENT_FILE_BYTES}")
        return result
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        result.errors.append(f"{label}: file is not valid UTF-8")
        return result
    except OSError as exc:
        result.errors.append(f"{label}: cannot read file ({exc.__class__.__name__})")
        return result
    try:
        front_text, body = split_frontmatter(text)
    except ValueError as exc:
        result.errors.append(f"{label}: {exc}")
        return result
    try:
        data = yaml.load(front_text, Loader=_UniqueKeyLoader)  # noqa: S506 - SafeLoader subclass
    except yaml.YAMLError as exc:
        result.errors.append(f"{label}: invalid YAML frontmatter: {' '.join(str(exc).split())}")
        return result
    if data is None:
        result.errors.append(f"{label}: frontmatter is empty")
    elif not isinstance(data, dict):
        result.errors.append(f"{label}: frontmatter must be a YAML mapping, got {_type_name(data)}")
    else:
        _agent_fields(data, path.stem, result, label)
    if not body.strip():
        result.errors.append(f"{label}: the body after the frontmatter is empty")
    return result


def validate_agents(folder: Path) -> tuple[list[tuple[str, Result]], str | None]:
    """Validate exactly the seven inventoried files of ``folder``. Returns (results, problem)."""
    if is_link(folder):
        return [], f"refusing to follow a symbolic link or junction: {folder}"
    if not folder.is_dir():
        return [], f"not a directory: {folder}"
    return [(name, validate_agent(folder / name)) for name in AGENT_FILES], None


def main(argv: list[str] | None = None) -> int:
    default_root = Path(__file__).resolve().parent.parent / "skills"
    parser = argparse.ArgumentParser(
        description="Structurally validate Agent Skills directories. Does not certify quality or safety.",
        epilog="Exit codes: 0 valid, 1 validation errors, 2 usage or I/O problem.",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help=f"a skill directory, or a directory of skills (default: {default_root})",
    )
    parser.add_argument(
        "--agents",
        type=Path,
        metavar="DIR",
        help="also validate exactly the seven PMC agent files in DIR (structure and fields only; other files "
             "in DIR are not listed or read). Without paths, only the agents are validated",
    )
    args = parser.parse_args(argv)
    paths = args.paths or ([] if args.agents is not None else [default_root])

    try:
        skills = discover(paths) if paths else []
    except (FileNotFoundError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not skills and args.agents is None:
        print("error: no skill directories found", file=sys.stderr)
        return EXIT_USAGE

    total_errors = total_warnings = 0
    for skill in skills:
        result = validate_skill(skill)
        for message in result.errors:
            print(f"ERROR   {message}")
        for message in result.warnings:
            print(f"WARNING {message}")
        total_errors += len(result.errors)
        total_warnings += len(result.warnings)
        if not result.errors:
            print(f"OK      {skill.name}")
    if args.agents is not None:
        results, problem = validate_agents(args.agents)
        if problem:
            print(f"error: {problem}", file=sys.stderr)
            return EXIT_USAGE
        for name, result in results:
            for message in result.errors:
                print(f"ERROR   {message}")
            for message in result.warnings:
                print(f"WARNING {message}")
            total_errors += len(result.errors)
            total_warnings += len(result.warnings)
            if not result.errors:
                print(f"OK      {name}")
        print(f"Checked {len(results)} agent file(s) (structure and fields only).")
    print(f"Checked {len(skills)} skill(s): {total_errors} error(s), {total_warnings} warning(s).")
    print("Structural check only: this does not certify quality, safety or behavior.")
    return EXIT_INVALID if total_errors else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
