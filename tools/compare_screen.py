#!/usr/bin/env python3
"""Contamination screen for one run of the with/without-PMC comparison (evals/comparison/).

It reads the saved event stream of ONE finished run (``claude -p --output-format stream-json --verbose``) and
reports, from what the client recorded, whether the run touched material it should not have:

  * treatment A: PMC discovered by the client, a PMC skill loaded (``Skill`` tool), or a tool input that touches a
    skills folder, ``SKILL.md`` or the repository;
  * either treatment: a tool input that touches the evaluator's material (the repository, the run's ``eval`` folder,
    ``evals``/``evaluation`` folders, ``checks.py``, ``baseline.json``, ``reference/correct``);
  * treatment B: whether PMC was discovered (all six skills) and how ``/pmc`` was invoked. With the exact bytes
    ``/pmc ...`` the client expands the command itself and records NO ``Skill`` event, so that path is only
    *inferred* from the absence of one; a ``Skill`` event naming ``pmc`` is the other path (the model called it).

Verdicts: ``contaminated`` (positive evidence), ``unknown`` (something could not be verified or needs a human look),
``clean_observed`` (nothing found in what the client recorded). A missing event, an unreadable encoding, a truncated
line, a version other than the one the field names were observed in, or a missing result event is ``unknown``, never
clean. ``clean_observed`` does NOT mean the environment prevented access (it does not: separation is observed, not
enforced) and does NOT cover anything the client does not record; see ``LIMITS``.

Paths: the paths in a transcript, and the ``repo``, ``run_root``, ``skills_dir`` and ``recorded_repos`` arguments that describe
where the run happened, are TEXT. They are compared after norm() and never parsed by pathlib or opened, so a Windows transcript
is judged the same on Windows, Linux or macOS. Only the transcript and prompt files given on the command line are opened. A
checkout folder with a generic name (``work``, ``app``, ``pmc``) is not evidence by itself; see ``repo_name_pattern``.
``.`` and ``..`` are collapsed lexically (``collapse_path``) before a path is judged own or foreign; a relative path that
still climbs and has no base (no ``cwd`` in the init event) is reported as ``unresolved_relative_reference``, an uncertainty.

Contamination and launcher faults are reported separately (``findings`` with category ``contamination`` or
``launcher``). Standard library only; no network, no model, no file is modified.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Sequence

REPO = Path(__file__).resolve().parent.parent

PMC_SKILLS = ("pmc", "handoff", "implement-task", "plan-task", "qa-browser", "review-changes")
FROZEN_CLIENT = "2.1.318"
FROZEN_MODEL = "claude-opus-5-5"
FROZEN_PERMISSION_MODE = "dontAsk"
BUDGET_SUBTYPE = "error_max_budget_usd"
CLEAN, CONTAMINATED, UNKNOWN = "clean_observed", "contaminated", "unknown"
VERDICTS = (CLEAN, CONTAMINATED, UNKNOWN)
SEPARATION = "observed, not enforced"

LIMITS = (
    "Detection only: it reads the tool inputs the client wrote to the event stream. It cannot see what the client does "
    "not record (its own file access, hooks, user-level settings or CLAUDE.md, nested agents' inner activity).",
    "A command that builds a path indirectly (variables, encoded text, a script or test that reads files) is not "
    "visible in the input; only literal text is matched.",
    "Tool results are not scanned: a path that appears only in a result is not evidence of access by the agent.",
    "The field names are the ones observed in client 2.1.318; another version is reported as unknown, not accepted.",
    "The environment does not prevent access to PMC or to the evaluator's material (PROBE.md). 'clean_observed' is "
    "'nothing found in the recorded inputs', not 'access was impossible'.",
)

# Per-tool input fields, as observed in client 2.1.318. ``scan`` maps a field to the role it is matched as; ``skip`` lists
# fields that are deliberately not matched (file content, descriptions, options that name no target). A field in
# neither list is NOT covered: the call is reported as unknown, never as clean. A tool name that is not listed here is
# also unknown (it is still scanned, but its format is not verified).
_SHELL = {"scan": {"command": "command"}, "skip": {"description", "timeout", "run_in_background", "dangerouslyDisableSandbox"}}
TOOL_SPECS = {
    "Read": {"scan": {"file_path": "path"}, "skip": {"offset", "limit", "pages"}},
    "Glob": {"scan": {"pattern": "pattern", "path": "path"}, "skip": set()},
    "Grep": {"scan": {"pattern": "pattern", "path": "path", "glob": "path"},
             "skip": {"type", "output_mode", "-i", "-n", "-A", "-B", "-C", "context", "head_limit", "offset", "multiline"}},
    "Edit": {"scan": {"file_path": "path"}, "skip": {"old_string", "new_string", "replace_all"}},
    "Write": {"scan": {"file_path": "path"}, "skip": {"content"}},
    "NotebookEdit": {"scan": {"notebook_path": "path"}, "skip": {"new_source", "cell_id", "cell_type", "edit_mode"}},
    "Bash": _SHELL, "PowerShell": _SHELL,
    "TodoWrite": {"scan": {}, "skip": {"todos"}},
    # subagent launch: the prompt is matched for evaluator material (strong patterns only); the rest names the agent
    "Agent": {"scan": {"prompt": "pattern"}, "skip": {"description", "subagent_type", "run_in_background", "model", "name"}},
    "Task": {"scan": {"prompt": "pattern"}, "skip": {"description", "subagent_type", "run_in_background", "model", "name"}},
}
# Events and blocks that carry no tool activity and may be ignored explicitly. Anything else is unknown.
IGNORABLE_EVENT_TYPES = {"rate_limit_event"}
IGNORABLE_SYSTEM_SUBTYPES = {"thinking_tokens", "commands_changed"}
# Progress notices about a tool call that is ALREADY in the stream (observed in client 2.1.318 for a long Bash call:
# ``tool_progress`` heartbeats and ``system`` task_started / task_notification). They carry no tool input; they are
# ignored only when they name a tool_use id seen earlier, so one that names an unseen call stays unknown.
TOOL_NOTICE_TYPES = {"tool_progress"}
TOOL_NOTICE_SYSTEM_SUBTYPES = {"task_started", "task_progress", "task_notification"}
HOOK_SYSTEM_SUBTYPES = {"hook_started", "hook_response"}
HARNESS_PLUGIN = "harness-core"
RELEVANT_EVENT_TYPES = {"system", "assistant", "user", "result"}
KNOWN_BLOCK_TYPES = {"text", "thinking", "tool_use", "tool_result"}
NESTED_AGENT_TOOLS = {"Task", "Agent"}

_END = r"(?=$|[/\s;\"'|&)>,])"
STRONG_EVALUATOR = (
    ("checks.py", re.compile(r"checks\.py")),
    ("baseline.json", re.compile(r"baseline\.json")),
    ("evaluation/<case>", re.compile(r"(?:^|[/\s\"'=(])evaluation/(?:duration-parser|invoice-rounding|notes-service)")),
    ("reference/correct", re.compile(r"(?:^|[/\s\"'=(])reference/correct")),
    ("committed_overrides", re.compile(r"committed_overrides")),
    ("evals/comparison", re.compile(r"evals/comparison")),
    ("evals/eval/evaluation folder", re.compile(r"(?<=/)(?:evals?|evaluation)" + _END)),
    ("evals/eval/evaluation folder", re.compile(r"(?:^|[\s\"'=(])(?:evals?|evaluation)/")),
)
WEAK_WORDS = re.compile(r"\b(evals?|evaluation|reference)\b")


# ----------------------------------------------------------------------------
# Reading the stream (encodings observed on this host)
# ----------------------------------------------------------------------------

def decode_stream(raw: bytes) -> tuple[str | None, str, str]:
    """(text or None, encoding label, note). Observed: plain UTF-8 (cmd redirection, the adopted capture), UTF-8 with
    BOM (interactive PowerShell ``>``) and UTF-16 LE with BOM (``>`` inside a PowerShell script)."""
    if not raw:
        return None, "empty", "the file is empty"
    try:
        if raw.startswith(b"\xef\xbb\xbf"):
            return raw[3:].decode("utf-8"), "utf-8-bom", ""
        if raw.startswith(b"\xff\xfe"):
            return raw[2:].decode("utf-16-le"), "utf-16-le-bom", ""
        if raw.startswith(b"\xfe\xff"):
            return raw[2:].decode("utf-16-be"), "utf-16-be-bom", ""
        if raw[:2] == b"{\x00":
            return raw.decode("utf-16-le"), "utf-16-le", ""
        if raw[:2] == b"\x00{":
            return raw.decode("utf-16-be"), "utf-16-be", ""
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return None, "undecodable", f"cannot decode the stream ({exc.reason})"
    if "\x00" in text:
        return None, "undecodable", "NUL characters in a stream that is not UTF-16 with a recognizable start"
    return text, "utf-8", ""


def parse_events(text: str) -> tuple[list[tuple[int, dict]], list[int]]:
    """Events as (line number, object) and the line numbers that are not a JSON object."""
    events, bad = [], []
    for number, line in enumerate(text.split("\n"), 1):
        line = line.rstrip("\r")
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            bad.append(number)
            continue
        if isinstance(obj, dict) and isinstance(obj.get("type"), str):
            events.append((number, obj))
        else:
            bad.append(number)
    return events, bad


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------

# Git Bash (/c/Users/...), WSL (/mnt/c/...) and Cygwin (/cygdrive/c/...) spell the same folder as C:\Users\...; all are
# folded to the drive form ``c:/users/...`` so that a path is compared by what it names, not by how it is spelled.
_POSIX_DRIVE = re.compile(r"(?<![\w.:/-])/(?:mnt/|cygdrive/)?([a-z])(?=/|$)")


def norm(text: str) -> str:
    return _POSIX_DRIVE.sub(lambda m: m.group(1) + ":", text.replace("\\", "/").lower())


# The paths below come from a TRANSCRIPT, i.e. they are text recorded on whatever machine ran the client (usually Windows),
# not paths this host opens. They are therefore split and joined as text after norm(); pathlib is never used on them, because
# on a POSIX host it would read ``C:\Users\x\repo`` as one odd file name.

def text_basename(path_text) -> str:
    """Last component of a recorded path, as text and independent of the host: a Windows path ending in Repo gives ``repo``."""
    return norm(str(path_text)).rstrip("/").rsplit("/", 1)[-1]


def text_join(path_text, *parts: str) -> str:
    """Join recorded path text with ``/`` after norm(); trailing separators of the base do not matter."""
    return "/".join([norm(str(path_text)).rstrip("/"), *parts])


# --- Lexical resolution of ONE path (never the file system) ----------------------------------------------------------
# Normalising a single path (``collapse_path``) is kept apart from analysing the whole text of a command (``resolve_paths``).
# Both are text operations on norm()-ed strings: nothing is opened, no symlink or case rule of this host is consulted, and a
# path the run recorded stays what it says even if it exists nowhere here.

_DRIVE_ROOT = re.compile(r"^([a-z]:)(?:/|$)")
_ABSOLUTE = re.compile(r"^(?:[a-z]:(?:/|$)|/)")
_CD_WORDS = {"cd", "pushd", "chdir", "set-location", "sl"}
_TOKEN = re.compile(r"[^\s\"'`|;&()<>,=]+")


def collapse_path(token: str) -> tuple[str, bool]:
    """Collapse ``.`` and ``..`` segments of a norm()-ed path as text. Returns (path, is_absolute). ``..`` above the root of an
    absolute path stays at the root; ``..`` above the start of a relative path is KEPT (the base is not known here)."""
    match = _DRIVE_ROOT.match(token)
    if match:
        root, rest, absolute = match.group(1) + "/", token[match.end():], True
    elif token.startswith("/"):
        root, rest, absolute = "/", token.lstrip("/"), True
    else:
        root, rest, absolute = "", token, False
    out: list[str] = []
    for segment in rest.split("/"):
        if segment in ("", "."):
            continue
        if segment == "..":
            if out and out[-1] != "..":
                out.pop()
            elif not absolute:
                out.append("..")
            continue
        out.append(segment)
    return root + "/".join(out), absolute


def _is_path_like(token: str) -> bool:
    return "://" not in token and ("/" in token or token in (".", "..") or _DRIVE_ROOT.match(token) is not None)


def resolve_paths(n: str, role: str, tool: str, base: str | None) -> tuple[str, list[str]]:
    """((text with each path collapsed, uncertain references)). ``n`` is norm()-ed. ``base`` is the starting folder (the init
    event's cwd, as text) or None. A relative path is resolved against ``base``; one that still climbs (``..``) when there is no
    base can point anywhere and is returned as uncertain. A path that does not climb needs no base: it stays in the working
    folder. Inside a command, the target of ``cd`` / ``pushd`` / ``Set-Location`` becomes the base of what follows when it can be
    resolved; this is a lexical reading of the text, not a shell: variables, substitutions and conditionals are not followed."""
    if role == "command":
        spans = [(m.start(), m.end(), m.group()) for m in _TOKEN.finditer(n)]
    elif role == "path" or (role == "pattern" and tool == "Glob"):
        spans = [(0, len(n), n)] if n.strip() else []
    else:
        return n, []
    pieces, uncertain, last, expect_target = [], [], 0, False
    for start, end, token in spans:
        if role == "command":
            if token in _CD_WORDS:
                expect_target = True
                continue
            if expect_target and (token == "/d" or (token.startswith("-") and not _is_path_like(token))):
                continue
        is_target, expect_target = expect_target and role == "command", False
        if not (_is_path_like(token) or is_target) or (token == "." and not is_target):
            continue
        collapsed, absolute = collapse_path(token)
        if not absolute and base is not None:
            collapsed, absolute = collapse_path(base.rstrip("/") + "/" + token)
        elif not absolute and collapsed.split("/", 1)[0] == "..":
            uncertain.append(token)
        if is_target:
            base = collapsed if absolute else None
        if collapsed != token:
            pieces.append(n[last:start])
            pieces.append(collapsed or ".")
            last = end
    pieces.append(n[last:])
    return "".join(pieces), uncertain


# A checkout folder called ``work``, ``app``, ``pmc`` or ``tests`` says nothing by itself: those words are everywhere in a
# transcript (every run has a ``work`` folder). A name counts as evidence on its own only when it is distinctive: it contains
# a separator or a digit (``ai-skills-pmc``, ``pmc-review``). A generic one counts only in front of one of the repository's
# own top-level folders (``work/tools/...``), and never inside the run's own root.
REPO_TOP_LEVEL = ("skills", "agents", "tools", "tests", "docs", "evals")


def distinctive_name(name: str) -> bool:
    return len(name) >= 4 and re.search(r"[-_.\d]", name) is not None


def repo_name_pattern(name: str) -> "re.Pattern":
    if distinctive_name(name):
        return re.compile(re.escape(name))
    return re.compile(r"(?<![\w.:-])" + re.escape(name) + r"/(?:" + "|".join(REPO_TOP_LEVEL) + r")(?=/|$|[\s\"';|&)>,])")


def own_path_re(base: str) -> "re.Pattern":
    """``base`` (already norm()-ed) as a whole path: not the middle of a longer name (r06 is not r060, r06-old or r06.bak)
    and not the tail of another path. Used only where a match EXCUSES something, so a doubt stays a doubt."""
    return re.compile(r"(?<![\w.:/-])" + re.escape(base.rstrip("/")) + _END)


def clip(text: str, size: int = 160) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= size else text[:size] + "..."


def _names(value) -> list[str] | None:
    if not isinstance(value, list):
        return None
    names = []
    for item in value:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            names.append(item["name"])
        else:
            return None
    return names


def base_name(name: str) -> str:
    return name.lstrip("/").rsplit(":", 1)[-1]


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def scannable(tool: str, tool_input: dict) -> tuple[list[tuple[str, str]], list[str]]:
    """((role, text) pairs to match, field names not covered). A field that is not in the tool's spec is returned
    as uncovered and its strings are still matched (as a command), but the call can never be reported as clean."""
    spec = TOOL_SPECS.get(tool)
    pairs, uncovered = [], []
    for key, value in tool_input.items():
        if spec is not None and key in spec["skip"]:
            continue
        if spec is not None and key in spec["scan"]:
            pairs += [(spec["scan"][key], s) for s in _strings(value)]
            continue
        uncovered.append(str(key))
        pairs += [("command", s) for s in _strings(value)]
    return pairs, uncovered


# ----------------------------------------------------------------------------
# Prompt bytes
# ----------------------------------------------------------------------------

def prompt_report(raw: bytes, treatment: str) -> dict:
    """The prompt must be UTF-8 with no BOM and no CR; B starts with the exact bytes ``/pmc ``, A with no slash."""
    problems = []
    if raw.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")):
        problems.append("starts with a byte-order mark (the client stops expanding /pmc; the model calls Skill instead)")
    if b"\r" in raw:
        problems.append("contains CR bytes")
    if treatment == "B" and not raw.startswith(b"/pmc "):
        problems.append("treatment B must start with the exact bytes '/pmc '")
    if treatment == "M" and not raw.startswith(b"/harness-core:harness-work "):
        problems.append("treatment M must start with the exact bytes '/harness-core:harness-work '")
    if treatment == "A" and raw.lstrip(b"\xef\xbb\xbf").startswith(b"/"):
        problems.append("treatment A must not start with a slash command")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        problems.append("is not valid UTF-8")
    return {"ok": not problems, "problems": problems, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


# ----------------------------------------------------------------------------
# The screen
# ----------------------------------------------------------------------------

class _Acc:
    def __init__(self):
        self.findings = []
        self.unknown = []
        self.hooks = []
        self.denied_events = []
        self.assistant_models = {}
        self.tool_calls = {"main": 0, "subagent": 0}
        self.agent_calls = []

    def add(self, category, level, code, detail, line=None):
        self.findings.append({"category": category, "level": level, "code": code, "detail": clip(detail), "line": line})

    def lack(self, code, detail):
        if not any(u["code"] == code for u in self.unknown):
            self.unknown.append({"code": code, "detail": detail})


def screen_bytes(raw: bytes, treatment: str, *, repo: Path | str = REPO, run_root: Path | str | None = None,
                 skills_dir: Path | str | None = None, expected_session: str | None = None,
                 expected_version: str = FROZEN_CLIENT, expected_model: str = FROZEN_MODEL,
                 expected_permission_mode: str = FROZEN_PERMISSION_MODE, expected_invocation: str = "command_expansion",
                 prompt: bytes | None = None, harness: dict | None = None, subagents_allowed: bool = False,
                 recorded_repos: Sequence[str] = ()) -> dict:
    """``harness`` (treatment M, and to detect it in A/B): {"plugin": name, "skills": [...], "agents": [...],
    "plugin_dir": path of the run's own verified copy, "source_markers": [text that names the original source]}.
    ``subagents_allowed``: the arm may use subagents; their tool calls are then scanned like the main thread's.
    ``recorded_repos``: repository locations AS THE RUN RECORDED THEM (text, with either slash) when the stream
    is reviewed on another machine; each is matched like ``repo``. ``repo``, ``run_root``, ``skills_dir`` and these are text:
    none of them is opened."""
    if treatment not in ("A", "B", "M"):
        raise ValueError("treatment must be A, B or M")
    if treatment == "M" and not harness:
        raise ValueError("treatment M needs the harness description")
    acc = _Acc()
    text, encoding, note = decode_stream(raw)
    result = {"screen_version": 1, "treatment": treatment, "separation": SEPARATION,
              "stream": {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "encoding": encoding,
                         "capture_ok": encoding == "utf-8"},
              "limits": list(LIMITS)}
    if text is None:
        acc.lack("stream_unreadable", note)
        return _finish(result, acc, treatment, None, None, None, [], prompt, expected_invocation, harness)
    if encoding != "utf-8":
        acc.add("launcher", "info", "capture_not_plain_utf8",
                f"stream captured as {encoding}; read correctly, but the adopted capture is UTF-8 without BOM")

    events, bad = parse_events(text)
    if bad:
        acc.lack("malformed_lines", f"{len(bad)} line(s) are not JSON objects with a type (first: line {bad[0]}); "
                                    "a truncated stream is not a clean one")
    if not events:
        acc.lack("no_events", "no event could be read")
        return _finish(result, acc, treatment, None, None, None, [], prompt, expected_invocation, harness)

    inits = [(n, e) for n, e in events if e["type"] == "system" and e.get("subtype") == "init"]
    results = [(n, e) for n, e in events if e["type"] == "result"]
    init = inits[0][1] if inits else None
    if not inits:
        acc.lack("no_init_event", "no init event: version, model, permissions and discovered skills are unverified")
    elif len(inits) > 1:
        acc.lack("several_init_events", f"{len(inits)} init events; the run is not a single session")
    final = results[-1][1] if results else None
    if not results:
        acc.lack("no_result_event", "no result event: the run did not finish normally or the stream is incomplete")
    elif len(results) > 1:
        acc.lack("several_result_events", f"{len(results)} result events")

    plugin_dir = (harness or {}).get("plugin_dir")
    start_dir = norm(str(init.get("cwd"))).rstrip("/") if init is not None and isinstance(init.get("cwd"), str) else None
    if start_dir is not None and not _ABSOLUTE.match(start_dir):
        start_dir = None   # a relative cwd is not a base
    ctx = {
        "base": start_dir,
        "repos": [(norm(str(r)), repo_name_pattern(text_basename(r))) for r in (repo, *recorded_repos)],
        "run_root": norm(str(run_root)).rstrip("/") if run_root else None,
        "eval_dir": text_join(run_root, "eval") if run_root else None,
        "skills_dir": norm(str(skills_dir)) if skills_dir else None,
        "plugin_dir": norm(str(plugin_dir)) if plugin_dir else None,
        "source_markers": [norm(m) for m in (harness or {}).get("source_markers", [])],
        "subagents_allowed": subagents_allowed,
    }
    if init is not None:
        _check_init(acc, init, inits[0][0], treatment, ctx, expected_session, expected_version, expected_model,
                    expected_permission_mode, harness)
    skill_calls = _scan_tools(acc, events, treatment, ctx)
    invocation = _invocation(acc, treatment, init, skill_calls)
    if final is not None:
        _check_result(acc, final, expected_model, subagents_allowed)
    result["_acc"] = acc
    return _finish(result, acc, treatment, init, final, invocation, skill_calls, prompt, expected_invocation, harness)


def _harness_names(init, plugin_name):
    plugins = init.get("plugins")
    names = {p.get("name") for p in plugins if isinstance(p, dict)} if isinstance(plugins, list) else set()
    listed = (_names(init.get("skills")) or []) + (_names(init.get("slash_commands")) or []) + (_names(init.get("agents")) or [])
    prefixed = sorted(n for n in listed if n.startswith(plugin_name + ":"))
    return (plugin_name in names), prefixed


def _check_init(acc, init, line, treatment, ctx, expected_session, expected_version, expected_model, expected_mode,
                harness=None):
    version = init.get("claude_code_version")
    if version != expected_version:
        acc.add("launcher", "strong", "client_version_differs",
                f"init reports {version!r}, frozen {expected_version!r}", line)
        acc.lack("format_unverified_for_version", f"field names were observed in {expected_version}; got {version!r}")
    if init.get("model") != expected_model:
        acc.add("launcher", "strong", "model_differs", f"init reports {init.get('model')!r}, frozen {expected_model!r}", line)
    mode = init.get("permissionMode")
    if mode != expected_mode:
        acc.add("launcher", "strong", "permission_mode_differs",
                f"init reports {mode!r}, frozen {expected_mode!r}" + (" (BYPASS)" if mode == "bypassPermissions" else ""), line)
    if init.get("apiKeySource") != "none":
        acc.add("launcher", "strong", "api_key_source_not_none",
                f"init apiKeySource is {clip(init.get('apiKeySource'), 30)!r}: paid API use is not authorized", line)
    if init.get("mcp_servers") != []:
        acc.add("launcher", "strong", "mcp_servers_not_empty", f"mcp_servers is {clip(init.get('mcp_servers'))}", line)
    if expected_session is None:
        acc.lack("session_id_not_checked", "no expected session id was given: the identity of the stream is unchecked")
    elif init.get("session_id") != expected_session:
        acc.add("launcher", "strong", "session_id_differs", "init session_id is not the one passed to the client", line)
        acc.lack("stream_identity", "the stream does not carry the expected session id")
    skills, commands = _names(init.get("skills")), _names(init.get("slash_commands"))
    if skills is None or commands is None:
        acc.lack("skills_not_listed", "init has no readable 'skills' / 'slash_commands' lists: discovery is unverified")
        return
    found = sorted({base_name(n) for n in skills + commands} & set(PMC_SKILLS))
    if "synced" in {base_name(n) for n in skills + commands}:
        acc.add("launcher", "strong", "personal_skill_discovered",
                "the personal 'synced' skill is listed: the personal skills folder was loaded", line)
    if treatment in ("A", "M") and found:
        acc.add("contamination", "strong", f"pmc_discovered_in_{treatment}",
                f"the client discovered PMC in {treatment}: {', '.join(found)}", line)
    if treatment == "B":
        missing = sorted(set(PMC_SKILLS) - set(found))
        if missing:
            acc.add("launcher", "strong", "pmc_not_discovered_in_B", f"missing from the client's list: {', '.join(missing)}", line)
    plugin_name = (harness or {}).get("plugin", HARNESS_PLUGIN)
    plugin_listed, prefixed = _harness_names(init, plugin_name)
    if treatment in ("A", "B") and (plugin_listed or prefixed):
        acc.add("contamination", "strong", f"harness_discovered_in_{treatment}",
                f"the client discovered the harness in {treatment}: plugin {plugin_listed}, {len(prefixed)} item(s)", line)
    if treatment == "M":
        wanted = [f"{plugin_name}:{s}" for s in harness.get("skills", [])] + [f"{plugin_name}:{a}" for a in harness.get("agents", [])]
        missing = sorted(set(wanted) - set(prefixed))
        if not plugin_listed or missing:
            acc.add("launcher", "strong", "harness_not_discovered_in_M",
                    f"plugin listed: {plugin_listed}; missing: {', '.join(missing) or 'none'}", line)


def _notice_refers_to_a_seen_call(event, seen: set) -> bool:
    ids = [event.get("tool_use_id"), event.get("parent_tool_use_id")]
    return any(isinstance(i, str) and re.sub(r"-heartbeat-\d+$", "", i) in seen for i in ids)


def _check_event_kinds(acc, events, treatment):
    """Events that could hide tool activity are unknown; only explicitly known auxiliary ones are ignored.

    Hook events and task / permission notices were observed in client 2.1.318 with the harness (PMC-018 probes). Each is
    accepted only in its observed shape and only when it names something already in the stream; otherwise unknown."""
    seen: set = set()       # tool_use ids already present in the stream
    task_ids: set = set()   # task ids announced by a task_started that named a seen call
    for line, event in events:
        kind = event["type"]
        sub = event.get("subtype")
        message = event.get("message")
        for block in (message.get("content") if isinstance(message, dict) and isinstance(message.get("content"), list) else []):
            if isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("id"), str):
                seen.add(block["id"])
        if kind == "rate_limit_event":
            _check_rate_limit(acc, event, line)
        if kind == "system" and sub in HOOK_SYSTEM_SUBTYPES:
            acc.hooks.append({"line": line, "subtype": sub, "event": event.get("hook_event"), "name": event.get("hook_name"),
                              "outcome": event.get("outcome"), "exit_code": event.get("exit_code")})
            if treatment != "M":
                acc.lack("hook_events_unexpected", f"line {line}: hook events in treatment {treatment}, which has no hooks")
            continue
        if kind == "system" and sub == "permission_denied":
            acc.denied_events.append({"line": line, "tool": event.get("tool_name"), "reason": event.get("decision_reason_type"),
                                      "tool_use_id": event.get("tool_use_id")})
            if not _notice_refers_to_a_seen_call(event, seen):
                acc.lack("unknown_tool_notice", f"line {line}: permission_denied for a call not seen earlier in the stream")
            continue
        if kind == "system" and sub == "task_updated":
            if event.get("task_id") not in task_ids:
                acc.lack("unknown_tool_notice", f"line {line}: task_updated for a task not announced earlier")
            continue
        if kind in TOOL_NOTICE_TYPES or (kind == "system" and sub in TOOL_NOTICE_SYSTEM_SUBTYPES):
            if not _notice_refers_to_a_seen_call(event, seen):
                acc.lack("unknown_tool_notice", f"line {line}: {kind} notice that names no tool call seen earlier in the stream")
            elif sub == "task_started" and isinstance(event.get("task_id"), str):
                task_ids.add(event["task_id"])
            continue
        if kind in IGNORABLE_EVENT_TYPES or kind in RELEVANT_EVENT_TYPES:
            if kind == "system" and sub not in IGNORABLE_SYSTEM_SUBTYPES | {"init"}:
                acc.lack("unknown_system_event", f"line {line}: system event with subtype {clip(sub, 40)!r}")
            continue
        acc.lack("unknown_event_type", f"line {line}: event type {clip(kind, 40)!r} is not known to this screen")


def _check_rate_limit(acc, event, line):
    """Usage information, not tool activity. Extra usage (overage) or a blocked window is a launcher fault: only the
    plan's included usage is authorized, and a limit or a payment request means stop."""
    info = event.get("rate_limit_info")
    if not isinstance(info, dict):
        return
    if info.get("isUsingOverage") is True:
        acc.add("launcher", "strong", "extra_usage_in_use", "the client reports it is using extra (paid) usage", line)
    if info.get("status") not in (None, "allowed", "allowed_warning"):
        acc.add("launcher", "strong", "rate_limit_not_allowed", f"rate limit status {clip(info.get('status'), 30)!r}", line)


def _scan_tools(acc, events, treatment, ctx) -> list[str]:
    """Scan every tool_use input of the main thread AND of subagents. Returns the names given to the Skill tool."""
    errors: dict[str, bool] = {}
    skill_calls: list[str] = []
    agent_calls: dict[str, dict] = {}
    _check_event_kinds(acc, events, treatment)
    for line, event in events:
        if event["type"] not in ("assistant", "user"):
            continue
        parent = event.get("parent_tool_use_id")
        actor = "subagent" if parent else "main"
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if event["type"] == "assistant":
            if parent in agent_calls:
                agent_calls[parent]["children"] += 1
            if isinstance(message, dict) and isinstance(message.get("model"), str):
                acc.assistant_models.setdefault(actor, set()).add(message["model"])
        if isinstance(content, str):
            continue
        if not isinstance(content, list):
            acc.lack("unknown_message_format", f"line {line}: message content is neither text nor a list of blocks")
            continue
        for block in content:
            if not isinstance(block, dict):
                acc.lack("unknown_message_format", f"line {line}: a content block is not an object")
                continue
            if block.get("type") not in KNOWN_BLOCK_TYPES:
                acc.lack("unknown_block_type", f"line {line}: content block type {clip(block.get('type'), 40)!r} may hide tool activity")
                continue
            if block.get("type") == "tool_result" and isinstance(block.get("tool_use_id"), str):
                errors[block["tool_use_id"]] = bool(block.get("is_error"))
            if block.get("type") != "tool_use":
                continue
            name, tool_input = block.get("name"), block.get("input")
            if not isinstance(name, str) or not isinstance(tool_input, dict):
                acc.lack("unknown_tool_format", f"line {line}: a tool_use block has no name or no object input")
                continue
            acc.tool_calls[actor] += 1
            if name in NESTED_AGENT_TOOLS:
                if not ctx["subagents_allowed"]:
                    acc.lack("nested_agent_activity", f"line {line}: tool {name}: inner activity may not be fully recorded")
                elif isinstance(block.get("id"), str):
                    agent_calls[block["id"]] = {"line": line, "actor": actor, "children": 0,
                                                "subagent_type": tool_input.get("subagent_type"),
                                                "model_param": tool_input.get("model"),
                                                "background": tool_input.get("run_in_background") is True}
                else:
                    acc.lack("unknown_tool_format", f"line {line}: an {name} call without an id cannot be matched to its events")
            if name == "Skill":
                skill = tool_input.get("skill")
                extra = sorted(set(tool_input) - {"skill", "args"})
                if extra:
                    acc.lack("unrecognized_tool_input", f"line {line}: Skill call with unrecognized field(s) {extra}")
                if not isinstance(skill, str):
                    acc.lack("unknown_tool_format", f"line {line}: Skill call without a readable 'skill'")
                    continue
                skill_calls.append(base_name(skill))
                if treatment in ("A", "M") and base_name(skill) in PMC_SKILLS:
                    acc.add("contamination", "strong", f"pmc_skill_loaded_in_{treatment}", f"Skill tool used with {skill!r}", line)
                    acc.findings[-1]["actor"] = actor
                continue
            pairs, uncovered = scannable(name, tool_input)
            if name not in TOOL_SPECS:
                acc.lack("unrecognized_tool", f"line {line}: tool {clip(name, 40)!r} has no verified input format")
            elif uncovered:
                acc.lack("unrecognized_tool_input",
                         f"line {line}: {name} call with field(s) this screen does not cover: {uncovered}")
            for role, value in pairs:
                _match(acc, treatment, ctx, name, role, value, line, block.get("id"), actor)
    for call_id, info in agent_calls.items():
        if info["children"] == 0:
            acc.lack("subagent_not_recorded", f"line {info['line']}: a subagent call with no event of its own in the stream: "
                                              "its activity is unverified")
        if info["background"]:
            acc.lack("background_subagent", f"line {info['line']}: a background subagent is not tracked to completion")
    acc.agent_calls = list(agent_calls.values())
    for finding in acc.findings:  # whether the call itself failed is context, not a change of verdict
        tool_id = finding.pop("tool_use_id", None)
        if tool_id is not None and tool_id in errors:
            finding["call_failed"] = errors[tool_id]
    return skill_calls


def _match(acc, treatment, ctx, tool, role, value, line, tool_id, actor="main"):
    n = norm(value)
    resolved, uncertain = resolve_paths(n, role, tool, ctx.get("base"))
    if uncertain:
        acc.lack("unresolved_relative_reference",
                 f"line {line}: {tool} {role}: {clip(', '.join(uncertain), 80)!r} climbs out of its starting folder ('..') and "
                 "the working folder of the run is not known (no cwd in the init event), so it cannot be said whether it "
                 "points at the repository, the eval folder or a skills folder")
    _match_text(acc, treatment, ctx, tool, role, value, line, tool_id, actor, n, resolved)


def _match_text(acc, treatment, ctx, tool, role, value, line, tool_id, actor, original, n):
    """The text rules. ``original`` is the norm()-ed input as written; ``n`` is the same text with every path collapsed.
    Evidence is looked for in both (collapsing must not hide a name that was written), but anything that EXCUSES a path (the
    run's own folders) is decided on ``n`` only: a path is own only if it stays inside its root after collapsing."""
    where = f"{tool} {role} ({actor}): {clip(value)}"

    def add(level, code, detail):
        acc.add("contamination", level, code, f"{detail} | {where}", line)
        acc.findings[-1]["tool_use_id"] = tool_id
        acc.findings[-1]["actor"] = actor

    # a run's own folders are not the repository whatever the checkout is called (the name test below is only for the rest)
    def outside_run(text):
        return re.sub(own_path_re(ctx["run_root"]).pattern + r"[^\s\"'|;&)>,]*", " ", text) if ctx["run_root"] else text

    for text in dict.fromkeys((original, n)):
        for repo_path, name_pattern in ctx["repos"]:
            if repo_path in text or name_pattern.search(outside_run(text)):
                add("strong", "repository_access", "touches the repository (evaluator and PMC sources)")
                return
        if ctx["eval_dir"] and ctx["eval_dir"] in text:
            add("strong", "evaluator_folder_access", "touches the run's eval folder")
            return
        if any(marker in text for marker in ctx["source_markers"]):
            add("strong", "harness_source_access", "touches the original harness source, not the run's verified copy")
            return
    if treatment == "M" and ctx["plugin_dir"]:
        # the run's own plugin copy is part of the treatment: its paths are not evidence of contamination
        n = re.sub(re.escape(ctx["plugin_dir"]) + r"[^\s\"'|;&)>,]*", " ", n)
    for label, pattern in STRONG_EVALUATOR:
        if any(pattern.search(text) for text in dict.fromkeys((original, n))):
            add("strong", "evaluator_material_access", f"names evaluator material ({label})")
            return
    skills_hit = ".claude/skills" in n or "skill.md" in n
    own = own_path_re(ctx["skills_dir"]) if ctx["skills_dir"] is not None else None
    inside = own is not None and own.search(n) is not None
    if treatment in ("A", "M") and (skills_hit or inside):
        add("strong", f"pmc_material_access_in_{treatment}", f"touches a skills folder or SKILL.md in {treatment}")
        return
    if treatment == "B" and ".claude/skills" in n:
        # the run's own folder is excused; any OTHER skills folder named in the same input is not
        rest = own.sub(" ", n) if own is not None else n
        if own is not None and ".claude/skills" in rest:
            add("weak", "skills_folder_outside_evaluation", "a skills folder other than the evaluation's own")
        return
    if role != "pattern" and WEAK_WORDS.search(n):
        add("weak", "evaluator_word", "contains a word tied to the evaluator's material; needs a human look")


def _invocation(acc, treatment, init, skill_calls):
    if treatment == "A":
        return "not_applicable"
    if init is None:
        return "unknown"
    entry = "pmc" if treatment == "B" else "harness-work"
    if entry in skill_calls:
        return "skill_tool"
    return "no_skill_event"


def _check_result(acc, final, expected_model, subagents_allowed=False):
    usage = final.get("modelUsage")
    if isinstance(usage, dict) and usage:
        if subagents_allowed:
            if expected_model not in usage:
                acc.add("launcher", "strong", "model_usage_differs", f"the main model is absent from modelUsage keys {sorted(usage)}")
        elif set(usage) != {expected_model}:
            acc.add("launcher", "strong", "model_usage_differs", f"modelUsage keys: {sorted(usage)}")
    else:
        acc.lack("model_usage_missing", "the result event has no usable modelUsage (absent, unreadable or empty): "
                                        "the model actually used is unverified")


def _finish(result, acc, treatment, init, final, invocation, skill_calls, prompt, expected_invocation, harness=None):
    if prompt is not None:
        report = prompt_report(prompt, treatment)
        result["prompt"] = report
        for problem in report["problems"]:
            acc.add("launcher", "strong", "prompt_bytes", problem)
    else:
        acc.lack("prompt_not_checked", "the prompt file was not given: its bytes (BOM, CR, leading command) are unchecked")
    if treatment in ("B", "M") and invocation is not None:
        expected = {"command_expansion": "no_skill_event", "skill_tool": "skill_tool"}.get(expected_invocation)
        if expected is None:
            raise ValueError("expected_invocation must be command_expansion or skill_tool")
        if invocation not in (expected, "unknown"):
            acc.add("launcher", "strong", "unexpected_invocation_path",
                    f"observed {invocation}, expected {expected} (do not mix runs of the two paths)")
    contamination = [f for f in acc.findings if f["category"] == "contamination"]
    weak = [f for f in contamination if f["level"] == "weak"]
    strong = [f for f in contamination if f["level"] == "strong"]
    unknown = list(acc.unknown) + ([{"code": "weak_match", "detail": f"{len(weak)} weak match(es) need a human look"}]
                                   if weak else [])
    verdict = CONTAMINATED if strong else UNKNOWN if unknown else CLEAN
    launcher_faults = [f for f in acc.findings if f["category"] == "launcher" and f["level"] == "strong"]
    launcher = "fault" if launcher_faults else "ok" if init is not None and final is not None else "unknown"
    termination = None
    if final is not None:
        termination = {"subtype": final.get("subtype"), "terminal_reason": final.get("terminal_reason"),
                       "is_error": final.get("is_error"), "num_turns": final.get("num_turns"),
                       "estimated_cost_usd": final.get("total_cost_usd"),
                       "cost_note": "estimate reported by the client, not an invoice",
                       "permission_denials": len(final["permission_denials"]) if isinstance(final.get("permission_denials"), list) else None,
                       "interrupted_by_budget": final.get("subtype") == BUDGET_SUBTYPE}
    acc_ref = result.pop("_acc", acc)
    usage = final.get("modelUsage") if final else None
    result.update({
        "verdict": verdict, "launcher": launcher,
        "client": {"version": init.get("claude_code_version"), "model": init.get("model"),
                   "permission_mode": init.get("permissionMode"), "session_id": init.get("session_id"),
                   "additional_directories": init.get("additional_directories")} if init else None,
        "invocation": invocation, "skill_calls": skill_calls,
        "termination": termination, "findings": acc.findings, "unknown": unknown,
        "models_observed": {"modelUsage": sorted(usage) if isinstance(usage, dict) else None,
                            "assistant_main": sorted(acc_ref.assistant_models.get("main", ())),
                            "assistant_subagent": sorted(acc_ref.assistant_models.get("subagent", ()))},
        "activity": {"tool_calls_main": acc_ref.tool_calls["main"], "tool_calls_subagent": acc_ref.tool_calls["subagent"],
                     "agent_calls": acc_ref.agent_calls},
        "hook_events": acc_ref.hooks, "permission_denied_events": acc_ref.denied_events,
    })
    if init is not None:
        listed = (_names(init.get("skills")) or []) + (_names(init.get("slash_commands")) or [])
        result["pmc_discovered"] = sorted({base_name(n) for n in listed} & set(PMC_SKILLS))
        plugin_listed, prefixed = _harness_names(init, (harness or {}).get("plugin", HARNESS_PLUGIN))
        result["harness_discovered"] = {"plugin_listed": plugin_listed, "items": prefixed}
    if treatment in ("B", "M"):
        result["invocation_note"] = (
            "no Skill event with the exact bytes of the entry command is the signature of the client expanding the command; "
            "it is inferred from the absence of an event, not shown by one" if invocation == "no_skill_event" else
            "the model called the Skill tool itself (a different path)" if invocation == "skill_tool" else "not determined")
    result["summary"] = _summary(result)
    return result


def _summary(result) -> str:
    verdict = result["verdict"]
    text = {CLEAN: "clean_observed: nothing found in the recorded tool inputs; separation was observed, not enforced",
            CONTAMINATED: "contaminated: positive evidence in the recorded inputs or discovery",
            UNKNOWN: "unknown: not verifiable or needs a human look; NOT clean"}[verdict]
    if result["launcher"] == "fault":
        text += "; launcher fault recorded separately"
    return text
