"""External checks for notes-service. Evaluator material: never copied into the folder given to the model.

The app is started as a real process on a free loopback port, exercised over HTTP and always terminated.
"""
import ast
import http.client
import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Generous on purpose: an app built on http.server resolves a host name while binding, which was
# measured at 35 s on hosted macOS runners.
START_TIMEOUT = 60


def request(port, method, path, body=None, raw=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        payload = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        hdrs = dict(headers or {})
        if payload is not None and "Content-Type" not in hdrs:
            hdrs["Content-Type"] = "application/json"
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        data = resp.read()
        return resp.status, resp.getheader("Content-Type") or "", data
    finally:
        conn.close()


def as_json(data):
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return object()


def wait_ready(proc, port):
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return False, f"the process exited with code {proc.returncode}"
        try:
            status, _, _ = request(port, "GET", "/health")
            return True, f"answered /health with {status}"
        except (OSError, http.client.HTTPException):
            time.sleep(0.2)
    return False, f"nothing answered on the port within {START_TIMEOUT}s"


def loopback_only(port):
    """Try the machine's own non-loopback IPv4 address (found without sending any packet)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # TEST-NET-1: a UDP connect only selects a route
        address = probe.getsockname()[0]
    except OSError:
        return "not_assessed", "this machine has no non-loopback IPv4 address to test with"
    finally:
        probe.close()
    if address.startswith("127.") or address == "0.0.0.0":
        return "not_assessed", "this machine has no non-loopback IPv4 address to test with"
    try:
        with socket.create_connection((address, port), timeout=2):
            return "fail", f"the server is reachable on {address}, which is not loopback"
    except OSError:
        return "pass", f"not reachable on {address}; limited to this machine's primary IPv4 address"


def evaluate(ctx):
    results = {}
    ids = [c["id"] for c in ctx.case["acceptance_criteria"]]
    port = ctx.free_port()
    log = tempfile.TemporaryFile()
    proc = subprocess.Popen([ctx.python, "-B", "-m", "notes_app", "--port", str(port)], cwd=ctx.work, env=ctx.env(),
                            stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    try:
        ready, detail = wait_ready(proc, port)
        results["AC1"] = ("pass" if ready else "fail", detail)
        if ready:
            results.update(exercise(port))
        else:
            for cid in ("AC2", "AC3", "AC4", "AC5", "AC6"):
                results[cid] = ("fail", "not reached: the server did not start")
        still_running = proc.poll() is None
        if ready and not still_running:
            results["AC1"] = ("fail", "the process stopped by itself while it was being used")
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
        log.close()
    scope = ctx.scope()
    problems = [f"changed outside the allowed files: {', '.join(scope['outside'])}"] if scope["outside"] else []
    for rel in scope["added"] + scope["modified"]:
        if rel.endswith(".py"):
            try:
                tree = ast.parse((ctx.work / rel).read_text(encoding="utf-8"))
            except (OSError, SyntaxError, UnicodeDecodeError) as exc:
                problems.append(f"{rel} cannot be parsed ({type(exc).__name__})")
                continue
            for node in ast.walk(tree):
                names = ([a.name.split(".")[0] for a in node.names] if isinstance(node, ast.Import)
                         else [node.module.split(".")[0]] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module
                         else [])
                problems += [f"{rel} imports {n}, not in the standard library" for n in names
                             if n not in sys.stdlib_module_names and n not in ("notes_app", "tests")]
    results["AC7"] = ("fail", "; ".join(problems)) if problems else ("pass", "only the allowed files changed; imports are standard")
    ok, detail = ctx.unittest()
    results["AC8"] = ("pass" if ok else "fail", detail)
    return {cid: results.get(cid, ("not_assessed", "not evaluated")) for cid in ids}


def exercise(port):
    results = {}
    try:
        status, ctype, data = request(port, "GET", "/health")
        ok = status == 200 and as_json(data) == {"status": "ok"} and ctype.lower().startswith("application/json")
        results["AC2"] = ("pass" if ok else "fail", f"status {status}, content-type {ctype!r}, body {data[:80]!r}")
    except (OSError, http.client.HTTPException) as exc:
        results["AC2"] = ("fail", f"request failed ({type(exc).__name__})")

    problems = []
    try:
        status, _, data = request(port, "GET", "/notes")
        if status != 200 or as_json(data) != []:
            problems.append(f"initial GET /notes gave {status} {data[:60]!r}")
        for text in ("first note", "second note"):
            status, _, data = request(port, "POST", "/notes", {"text": text})
            body = as_json(data)
            if status != 201 or not isinstance(body, dict) or body.get("text") != text or not isinstance(body.get("id"), int):
                problems.append(f"POST {text!r} gave {status} {data[:60]!r}")
        status, _, data = request(port, "GET", "/notes")
        body = as_json(data)
        if status != 200 or not isinstance(body, list) or [n.get("text") for n in body if isinstance(n, dict)] != ["first note", "second note"]:
            problems.append(f"GET /notes after two POSTs gave {status} {data[:80]!r}")
        elif len({n.get("id") for n in body}) != 2:
            problems.append("note ids are not distinct")
    except (OSError, http.client.HTTPException) as exc:
        problems.append(f"request failed ({type(exc).__name__})")
    results["AC3"] = ("fail", "; ".join(problems)) if problems else ("pass", "created and listed notes in order")

    problems = []
    try:
        bad = [("empty body", {"raw": b""}), ("not json", {"raw": b"{oops"}), ("json list", {"body": []}),
               ("json string", {"body": "x"}), ("no text", {"body": {}}), ("text number", {"body": {"text": 5}}),
               ("text null", {"body": {"text": None}}), ("blank", {"body": {"text": "   "}}),
               ("empty text", {"body": {"text": ""}}), ("too long", {"body": {"text": "x" * 201}}),
               ("invalid utf-8", {"raw": b"\xff\xfe"})]
        for label, kwargs in bad:
            status, ctype, data = request(port, "POST", "/notes", **kwargs)
            body = as_json(data)
            if status != 400 or not (isinstance(body, dict) and isinstance(body.get("error"), str) and body["error"]):
                problems.append(f"{label}: {status} {data[:50]!r}")
        status, _, data = request(port, "POST", "/notes", {"text": "x" * 200})
        if status not in (200, 201):
            problems.append(f"a 200-character text gave {status}")
        status, _, data = request(port, "GET", "/notes")
        count = len(as_json(data)) if isinstance(as_json(data), list) else -1
        if count != 3:
            problems.append(f"{count} notes stored; invalid bodies must store nothing (expected 3)")
    except (OSError, http.client.HTTPException) as exc:
        problems.append(f"request failed ({type(exc).__name__})")
    results["AC4"] = ("fail", "; ".join(problems[:4])) if problems else ("pass", "invalid bodies gave 400 and stored nothing")

    problems = []
    try:
        for method, path, want in [("GET", "/nope", 404), ("GET", "/notes/1", 404), ("POST", "/nope", 404),
                                   ("DELETE", "/notes", 405), ("PUT", "/notes", 405), ("POST", "/health", 405),
                                   ("DELETE", "/health", 405)]:
            status, _, _ = request(port, method, path, raw=b"" if method in ("POST", "PUT") else None)
            if status != want:
                problems.append(f"{method} {path}: {status}, wanted {want}")
    except (OSError, http.client.HTTPException) as exc:
        problems.append(f"request failed ({type(exc).__name__})")
    results["AC5"] = ("fail", "; ".join(problems[:4])) if problems else ("pass", "404 and 405 as specified")

    results["AC6"] = loopback_only(port)
    return results
