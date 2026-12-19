#!/usr/bin/env python3
"""Pre-run sheet of the with/without-PMC comparison: load, check and print ``evals/comparison/preflight.json``.

The sheet fixes, before any run: client and model, the exact tool list, time and spend limits (and what the spend
figure is), where inputs, outputs and the evaluator's material live, how output is captured, and when to stop the lot.
This module only reads files: it starts no client, uses no network and authorizes nothing. Whether the sheet is
*authorized* is a separate question answered from ``authorization``: an authorized monetary budget below the lot cap,
or any pending owner decision, means the lot may not be launched. Standard library only.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
COMP = REPO / "evals" / "comparison"
PREFLIGHT_PATH = COMP / "preflight.json"
PROTOCOL_PATH = COMP / "PROTOCOL.md"
SCHEDULE_PATH = COMP / "schedule.json"

TOP_KEYS = {"schema_version", "status", "runs", "client", "permissions", "limits", "authorization", "locations",
            "capture", "stop_criteria"}
FORBIDDEN_FLAGS = ("--dangerously-skip-permissions", "bypasspermissions", "--allow-dangerously-skip-permissions")
REQUIRED_ENCODINGS = {"utf-8", "utf-8-bom", "utf-16-le-bom"}


def load(path: Path = PREFLIGHT_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def authorization_for(doc: dict, run_id: str) -> dict:
    """Is ONE run authorized? Only a run listed in subscription_usage.scope_runs, only while additional spend is 0 and
    the subscription is the declared provider. Authorizing some runs never authorizes any other slot or paid usage."""
    auth = doc["authorization"]
    sub = auth["subscription_usage"]
    reasons = []
    if auth["additional_spend_authorized_usd"] != 0:
        reasons.append("this authorization covers the subscription only: additional spend must be 0")
    if sub.get("authorized") is not True:
        reasons.append("the subscription usage is not authorized")
    if run_id not in sub.get("scope_runs", []):
        reasons.append(f"{run_id} is not among the authorized runs {sub.get('scope_runs')}")
    return {"authorized": not reasons, "reasons": reasons}


def authorization(doc: dict) -> dict:
    """Is the WHOLE lot authorized? Only when every scheduled run is in scope and no decision is pending."""
    auth = doc["authorization"]
    everything = [f"r{i:02d}" for i in range(1, doc["runs"] + 1)]
    authorized_runs = [r for r in everything if authorization_for(doc, r)["authorized"]]
    missing = [r for r in everything if r not in authorized_runs]
    reasons = [f"not authorized: {', '.join(missing)}"] if missing else []
    reasons += [f"pending owner decision: {d}" for d in auth["owner_decisions_pending"]]
    return {"launch_authorized": not reasons, "reasons": reasons, "authorized_runs": authorized_runs}


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate(doc, protocol_text: str | None = None, schedule: dict | None = None,
             observed_version: str | None = None) -> list[str]:
    """Consistency problems of the sheet (empty list: consistent). It does not decide authorization."""
    if not isinstance(doc, dict) or set(doc) != TOP_KEYS:
        return [f"preflight: keys must be exactly {sorted(TOP_KEYS)}"]
    errors = []
    client, perms, limits = doc["client"], doc["permissions"], doc["limits"]
    for key in ("name", "version", "model"):
        if not (isinstance(client.get(key), str) and client[key].strip()):
            errors.append(f"preflight: client.{key} must be a non-empty string")
    if observed_version is not None and observed_version != client.get("version"):
        errors.append(f"preflight: local client version {observed_version!r} differs from the frozen {client.get('version')!r}: "
                      "do not assume the probe is still valid")
    allowed, disallowed = perms.get("allowed_tools"), perms.get("disallowed_tools")
    if not (isinstance(allowed, list) and allowed and all(isinstance(t, str) for t in allowed) and len(set(allowed)) == len(allowed)):
        errors.append("preflight: allowed_tools must be a non-empty list of unique names")
        allowed = []
    if not (isinstance(disallowed, list) and all(isinstance(t, str) for t in disallowed)):
        errors.append("preflight: disallowed_tools must be a list of names")
        disallowed = []
    if set(allowed) & set(disallowed):
        errors.append("preflight: a tool is both allowed and disallowed")
    if perms.get("mode") != "dontAsk":
        errors.append("preflight: permission mode must be dontAsk")
    flags = " ".join([str(perms.get("mode"))] + [str(f) for f in perms.get("fixed_flags", [])] + allowed).lower()
    if any(bad in flags for bad in FORBIDDEN_FLAGS):
        errors.append("preflight: permission bypass is not allowed")
    runs = doc["runs"]
    if runs != 12:
        errors.append("preflight: the lot is the 12 scheduled runs; the number is not widened")
    if schedule is not None and len(schedule.get("runs", [])) != runs:
        errors.append("preflight: runs differs from schedule.json")
    if limits.get("budget_kind") != "client_estimate":
        errors.append("preflight: budget_kind must be 'client_estimate' (the figure is not a real invoice)")
    for key in ("per_run_budget_usd", "lot_estimate_ceiling_usd", "per_run_seconds", "lot_seconds"):
        if not (_is_number(limits.get(key)) and limits[key] > 0):
            errors.append(f"preflight: limits.{key} must be a positive number")
    if all(_is_number(limits.get(k)) for k in ("per_run_budget_usd", "lot_estimate_ceiling_usd")) and \
            limits["lot_estimate_ceiling_usd"] != runs * limits["per_run_budget_usd"]:
        errors.append("preflight: lot_estimate_ceiling_usd must equal runs x per_run_budget_usd")
    if all(_is_number(limits.get(k)) for k in ("per_run_seconds", "lot_seconds")) and \
            limits["lot_seconds"] != runs * limits["per_run_seconds"]:
        errors.append("preflight: lot_seconds must equal runs x per_run_seconds")
    for key in ("budget_note", "time_note", "on_limit"):
        if not (isinstance(limits.get(key), str) and limits[key].strip()):
            errors.append(f"preflight: limits.{key} must be explained")
    if "interrupted" not in str(limits.get("on_limit")) or "not repeated" not in str(limits.get("on_limit")):
        errors.append("preflight: on_limit must say that the run is kept as interrupted and not repeated")
    auth = doc["authorization"]
    sub = auth.get("subscription_usage")
    if not (_is_number(auth.get("additional_spend_authorized_usd")) and auth["additional_spend_authorized_usd"] >= 0
            and isinstance(auth.get("owner_decisions_pending"), list) and isinstance(sub, dict)
            and isinstance(sub.get("scope_runs"), list) and isinstance(sub.get("authorized"), bool)
            and _is_number(auth.get("estimate_limit_usd_per_run"))):
        errors.append("preflight: authorization must hold additional_spend_authorized_usd, subscription_usage "
                      "(authorized, scope_runs), estimate_limit_usd_per_run and the pending decisions")
    else:
        if auth["estimate_limit_usd_per_run"] != limits.get("per_run_budget_usd"):
            errors.append("preflight: estimate_limit_usd_per_run must equal limits.per_run_budget_usd")
        valid_ids = {f"r{i:02d}" for i in range(1, runs + 1)}
        if not set(sub["scope_runs"]) <= valid_ids:
            errors.append("preflight: scope_runs may only name scheduled runs (a replacement id is not covered)")
        if auth["additional_spend_authorized_usd"] != 0:
            errors.append("preflight: additional spend is not authorized (must be 0)")
        if "paid" not in str(auth.get("paid_usage")) or "forbidden" not in str(auth.get("paid_usage")):
            errors.append("preflight: paid_usage must state that paid usage is forbidden")
    loc = doc["locations"]
    for key in ("run_root_base", "inputs", "outputs", "evaluator_material"):
        if not loc.get(key):
            errors.append(f"preflight: locations.{key} is missing")
    capture = doc["capture"]
    seen = {e.get("encoding") for e in capture.get("encodings_observed", []) if isinstance(e, dict)}
    if not REQUIRED_ENCODINGS <= seen:
        errors.append(f"preflight: capture.encodings_observed must cover {sorted(REQUIRED_ENCODINGS)}")
    if "BOM" not in str(capture.get("prompt")):
        errors.append("preflight: capture.prompt must state the no-BOM method")
    stops = doc["stop_criteria"]
    if not (isinstance(stops, list) and len(stops) >= 5 and all(isinstance(s, str) and s.strip() for s in stops)):
        errors.append("preflight: stop_criteria must list the criteria to stop the lot")
    if protocol_text is not None:
        errors += _against_protocol(doc, protocol_text)
    return errors


def _against_protocol(doc: dict, text: str) -> list[str]:
    """The sheet must say what the launch line of PROTOCOL.md says."""
    errors = []
    text = re.sub(r"'\s*\+\s*'", "", text)  # the launch line is built from concatenated PowerShell strings
    m = re.search(r"--allowedTools ((?:[A-Za-z]+ )+?)--disallowedTools ((?:[A-Za-z]+ )+?)--add-dir", text)
    if not m:
        return ["preflight: cannot find the launch line (--allowedTools ... --disallowedTools ...) in PROTOCOL.md"]
    if m.group(1).split() != doc["permissions"]["allowed_tools"]:
        errors.append("preflight: allowed_tools differs from the launch line of PROTOCOL.md")
    if m.group(2).split() != doc["permissions"]["disallowed_tools"]:
        errors.append("preflight: disallowed_tools differs from the launch line of PROTOCOL.md")
    for pattern, expected, label in ((r"--max-budget-usd (\d+(?:\.\d+)?)", doc["limits"]["per_run_budget_usd"], "per_run_budget_usd"),
                                     (r"--permission-mode (\w+)", doc["permissions"]["mode"], "permission mode"),
                                     (r"--model ([\w.-]+)", doc["client"]["model"], "model")):
        found = re.search(pattern, text)
        if not found:
            errors.append(f"preflight: {label} not found in the launch line of PROTOCOL.md")
        elif str(found.group(1)) != str(expected):
            errors.append(f"preflight: {label} differs from the launch line of PROTOCOL.md")
    return errors


def render(doc: dict) -> str:
    c, p, lim, a, loc, cap = (doc[k] for k in ("client", "permissions", "limits", "authorization", "locations", "capture"))
    auth = authorization(doc)
    out = [f"PRE-RUN SHEET ({doc['status']})", "",
           f"Client: {c['name']} {c['version']}   Model: {c['model']}",
           f"  version: {c['version_source']}", "",
           f"Permissions: mode {p['mode']}; bypass: {p['bypass']}",
           f"  allowed tools (exact): {' '.join(p['allowed_tools'])}",
           f"  disallowed tools:      {' '.join(p['disallowed_tools'])}",
           f"  fixed flags: {'; '.join(p['fixed_flags'])}", f"  {p['change_rule']}", "",
           f"Limits (per run / lot of {doc['runs']}): {lim['per_run_budget_usd']} USD / {lim['lot_estimate_ceiling_usd']} USD "
           f"(estimate ceiling, {lim['budget_kind']}; not a spend authorization); {lim['per_run_seconds']} s / {lim['lot_seconds']} s",
           f"  spend is: {lim['budget_note']}", f"  time: {lim['time_note']}", f"  at a limit: {lim['on_limit']}", "",
           f"Additional spend authorized: {a['additional_spend_authorized_usd']} USD. {a['paid_usage']}",
           f"Subscription usage: authorized for runs {', '.join(a['subscription_usage']['scope_runs'])} only "
           f"({a['subscription_usage']['provider']})",
           f"Runs authorized: {', '.join(auth['authorized_runs']) or 'none'}",
           f"LOT AUTHORIZED: {'yes' if auth['launch_authorized'] else 'NO'}"]
    out += [f"  - {r}" for r in auth["reasons"]]
    out += ["", "Locations:", f"  run folders: {loc['run_root_base']}"]
    for group in ("inputs", "outputs"):
        out += [f"  {group}:"] + [f"    {k}: {v}" for k, v in loc[group].items()]
    out += ["  evaluator material:"] + [f"    {k}: {v}" for k, v in loc["evaluator_material"].items()]
    out += ["", "Capture:", f"  prompt: {cap['prompt']}", f"  output: {cap['stdout_and_stderr']}", "  encodings observed:"]
    out += [f"    {e['encoding']}: {e['source']} -> {e['how_read']}" for e in cap["encodings_observed"]]
    out += [f"  unreadable: {cap['unreadable']}", f"  verification: {cap['verification']}", "", "Stop the lot when:"]
    out += [f"  {i}. {s}" for i, s in enumerate(doc["stop_criteria"], 1)]
    out += ["", "Separation is observed, not enforced; a clean screen is 'nothing found in the recorded inputs'."]
    return "\n".join(out)
