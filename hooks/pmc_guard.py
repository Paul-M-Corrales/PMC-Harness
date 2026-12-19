#!/usr/bin/env python3
"""PreToolUse guard for PMC Harness. Deterministic, zero tokens. Defence in depth, NOT a sandbox.

Exit 2 = blocked (reason on stderr). An "ask" decision leaves it to the person.
Optional project file .claude/guard.json may ADD rules ({"denyRead": [], "denyCommands": [], "askCommands": []});
it cannot remove the defaults. Unreadable input or configuration fails closed.
"""
import json
import re
import sys
from pathlib import Path

DEFAULTS = {
    "denyRead": [r"(^|/)\.env(\.(?!example)[^/]*)?$", r"\.(pem|key|p12|pfx|token)$", r"(^|/)secrets?(/|$)",
                 r"(^|/)credentials[^/]*\.json$", r"(^|/)\.ssh(/|$)"],
    "denyCommands": [r"\brm\s+(-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r)\b", r"\bRemove-Item\b.*-Recurse",
                     r"\bgit\s+push\b.*(--force|\s-f\b)", r"\bgit\s+reset\s+--hard\b", r"\bgit\s+clean\s+-[a-z]*f"],
    "askCommands": [r"\bgit\s+push\b", r"\b(npm|pnpm|yarn)\s+(i|install|add|publish)\b", r"\bpip3?\s+install\b",
                    r"\b(curl|wget|Invoke-WebRequest)\b"],
}


def load_rules(cwd):
    path = Path(cwd) / ".claude" / "guard.json"
    extra = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return {k: [re.compile(p, re.I) for p in v + list(extra.get(k, []))] for k, v in DEFAULTS.items()}


def decide(data, rules):
    tool = data.get("tool_name", "")
    args = data.get("tool_input") or {}
    hit = lambda key, text: any(r.search(text) for r in rules[key])
    # Search filters count as paths: wildcards are dropped so ".env*" or "**/*.pem" still match.
    plain = lambda value: re.sub(r"[*?{}]", "", str(value).replace("\\", "/"))
    keys = ("file_path", "path", "notebook_path", "glob") + (("pattern",) if tool == "Glob" else ())
    def expand(value):  # "*.{pem,key}" is tested as ".pem" and ".key"
        m = re.match(r"^(.*)\{([^{}]*)\}(.*)$", str(value))
        return [v for x in m[2].split(",") for v in expand(m[1] + x + m[3])] if m else [plain(value)]

    for key in keys:
        if args.get(key) and any(hit("denyRead", v) for v in expand(args[key])):
            return "deny", "secret or credential file"
    if tool in ("Bash", "PowerShell"):
        command = str(args.get("command", ""))
        if hit("denyCommands", command):
            return "deny", "destructive command"
        if any(hit("denyRead", v) for w in re.split(r"""[\s"'=<>|;&()]+""", command) if w for v in expand(w)):
            return "deny", "command touches a secret or credential file"
        if hit("askCommands", command):
            return "ask", "publishes, installs or downloads: needs your confirmation"
    return "pass", ""


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        action, reason = decide(data, load_rules(data.get("cwd") or "."))
    except Exception as error:  # fail closed
        print(f"PMC guard failed closed: {error}", file=sys.stderr)
        return 2
    if action == "deny":
        print(f"PMC guard: {reason}", file=sys.stderr)
        return 2
    if action == "ask":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                                 "permissionDecisionReason": f"PMC guard: {reason}"}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
