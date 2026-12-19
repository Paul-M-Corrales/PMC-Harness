#!/usr/bin/env python3
"""Launch ONE process of the with/without-PMC comparison with an effective, verifiable time limit (Windows).

What it does, and nothing more:

  * starts the given argument list (no shell, no text pipeline) with stdin read from a file and stdout / stderr
    written straight to files the process inherits, so partial output survives a timeout or a crash;
  * puts the process in a Windows *job object* before it runs a single instruction (it is created suspended, assigned,
    then resumed), so the process AND every descendant it creates inside the job belong to one set;
  * measures time with ``time.monotonic()``; at the limit it terminates that job (only its own processes: nothing is
    searched or closed by name) and then asks the job how many processes are still active;
  * reports the cleanup as ``confirmed`` only when the job reports zero active processes, ``incomplete`` otherwise.
    An incomplete cleanup is written to ``launcher.json`` and BLOCKS the next launch from the same runs folder until a
    person has looked at it;
  * always leaves ``transcript.jsonl``, ``stderr.txt`` and ``launcher.json`` (start, end, duration, outcome, exit code,
    timeout, cleanup), even when the process cannot start; refuses to overwrite any of them; never retries.

Outcomes: ``start_failed`` (the process never ran), ``exited`` (it ended by itself, whatever its exit code) and
``timeout`` (stopped at the limit). A timeout is a kept, interrupted result; this module never marks a run invalid.

NOT provided (do not claim it): isolation or a security boundary. A descendant that breaks away from the job (a program
that asks for ``CREATE_BREAKAWAY_FROM_JOB`` where the job allows it; this job does not set the breakaway flag, so a normal
child cannot) or a process started by a service on the process's behalf is outside what is verified. The job does not
limit files, network, memory or CPU. Standard library (ctypes) only; Windows only; it launches no model by itself.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
TRANSCRIPT, STDERR, LAUNCHER = "transcript.jsonl", "stderr.txt", "launcher.json"
CREATE_SUSPENDED = 0x00000004
ENV_PREFIXES = re.compile(r"^(CLAUDE|ANTHROPIC)", re.IGNORECASE)
CONTAINMENT = ("Windows job object: terminates the launched process and the descendants created inside the job and "
               "verifies that none is left. It is not isolation: it does not restrict files, network, memory or CPU, and "
               "a process outside the job is neither seen nor stopped.")


class LaunchRefused(Exception):
    """Nothing was started: unsupported platform, a bad argument, an existing file, or a blocked folder."""


# ----------------------------------------------------------------------------
# Windows job object (ctypes)
# ----------------------------------------------------------------------------

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")

    class _BasicLimit(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [("Basic", _BasicLimit), ("Io", _IoCounters), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _Accounting(ctypes.Structure):
        _fields_ = [("TotalUserTime", ctypes.c_longlong), ("TotalKernelTime", ctypes.c_longlong),
                    ("ThisPeriodUserTime", ctypes.c_longlong), ("ThisPeriodKernelTime", ctypes.c_longlong),
                    ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                    ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]

    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID]
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]


class Job:
    """One job object. Closing it also kills what is left (KILL_ON_JOB_CLOSE), as a last safety net."""

    def __init__(self):
        if not IS_WINDOWS:
            raise LaunchRefused("this launcher needs Windows (job objects); nothing was started")
        self.handle = _k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObject failed")
        try:
            info = _ExtendedLimit()
            info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (no breakaway flag is set)
            if not _k32.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
        except BaseException:
            self.close()  # a job that could not be prepared is not leaked
            raise

    def assign_and_resume(self, pid: int) -> None:
        process = _k32.OpenProcess(0x1F0FFF, False, pid)  # PROCESS_ALL_ACCESS for our own child
        if not process:
            raise OSError(ctypes.get_last_error(), "OpenProcess failed")
        try:
            if not _k32.AssignProcessToJobObject(self.handle, process):
                raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
            if _ntdll.NtResumeProcess(process) != 0:
                raise OSError(0, "NtResumeProcess failed")
        finally:
            _k32.CloseHandle(process)

    def terminate(self) -> None:
        if not _k32.TerminateJobObject(self.handle, 1):
            raise OSError(ctypes.get_last_error(), "TerminateJobObject failed")

    def active(self) -> int:
        info = _Accounting()
        if not _k32.QueryInformationJobObject(self.handle, 1, ctypes.byref(info), ctypes.sizeof(info), None):
            raise OSError(ctypes.get_last_error(), "QueryInformationJobObject failed")
        return int(info.ActiveProcesses)

    def close(self) -> None:
        """Close the handle. With KILL_ON_JOB_CLOSE this also ends what is left in the job (a safety net only: it is
        not a verification). Raises OSError if the handle could not be closed."""
        handle, self.handle = self.handle, None
        if handle and not _k32.CloseHandle(handle):
            raise OSError(ctypes.get_last_error(), "CloseHandle failed")


# ----------------------------------------------------------------------------
# Folder rules
# ----------------------------------------------------------------------------

def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def blocked_by(runs_base: Path) -> list[str]:
    """Run folders under ``runs_base`` whose launcher record says the cleanup is not confirmed (or cannot be read, or
    still says 'running': a launcher that died mid-run). Their presence blocks the next launch."""
    blocked = []
    base = Path(runs_base)
    for folder in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        path = folder / "eval" / LAUNCHER
        if not path.exists():
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            status = record["cleanup"]["status"]
        except (OSError, ValueError, KeyError, TypeError):
            blocked.append(f"{folder.name}: launcher.json unreadable")
            continue
        if status not in ("confirmed", "not_applicable"):
            blocked.append(f"{folder.name}: cleanup {status}")
    return blocked


def _write_launcher(path: Path, record: dict, create: bool) -> None:
    data = (json.dumps(record, indent=2) + "\n").encode("utf-8")
    if create:
        with open(path, "xb") as handle:
            handle.write(data)
        return
    # Same pattern as tools/sync_pmc_scripts.py: an exclusive temporary with a random name in the destination folder
    # (mkstemp uses O_EXCL, so it never follows or reuses an existing name or link), written through its descriptor and
    # then moved over the record. Only the temporary this call created is ever removed.
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def child_env(base: dict | None = None) -> tuple[dict, list[str]]:
    """The environment for the child with what a parent Claude Code session exports removed (names are returned)."""
    source = dict(os.environ if base is None else base)
    removed = sorted(k for k in source if ENV_PREFIXES.match(k))
    return {k: v for k, v in source.items() if k not in removed}, removed


# ----------------------------------------------------------------------------
# The launch
# ----------------------------------------------------------------------------

def launch_process(argv: list[str], *, run_id: str, eval_dir: Path, cwd: Path, stdin_path: Path | None,
                   limit_seconds: float, env: dict | None = None, runs_base: Path | None = None,
                   grace_seconds: float = 10.0, extra: dict | None = None) -> dict:
    """Run ``argv`` once. Returns the launcher record (also written to ``eval_dir/launcher.json``)."""
    import subprocess
    if not IS_WINDOWS:
        raise LaunchRefused("this launcher needs Windows (job objects); nothing was started")
    if not (isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv)):
        raise LaunchRefused("argv must be a non-empty list of strings (no shell is used)")
    if not (isinstance(limit_seconds, (int, float)) and not isinstance(limit_seconds, bool) and limit_seconds > 0):
        raise LaunchRefused("the time limit must be a positive number of seconds")
    eval_dir, cwd = Path(eval_dir), Path(cwd)
    if runs_base is not None:
        problems = blocked_by(Path(runs_base))
        if problems:
            raise LaunchRefused("the next run is blocked until a person clears: " + "; ".join(problems))
    if not eval_dir.is_dir() or not cwd.is_dir():
        raise LaunchRefused("eval_dir and cwd must be existing folders")
    if stdin_path is not None and not Path(stdin_path).is_file():
        raise LaunchRefused(f"the input file does not exist: {stdin_path}")
    paths = {name: eval_dir / name for name in (TRANSCRIPT, STDERR, LAUNCHER)}
    existing = [name for name, p in paths.items() if p.exists()]
    if existing:
        raise LaunchRefused(f"refusing to overwrite the files of an existing run: {', '.join(existing)}")

    record = {"schema_version": 1, "run_id": run_id, "argv": list(argv), "cwd": str(cwd),
              "stdin": str(stdin_path) if stdin_path else None, "stdout": str(paths[TRANSCRIPT]),
              "stderr": str(paths[STDERR]), "limit_seconds": limit_seconds, "started_utc": _now(), "ended_utc": None,
              "duration_seconds": None, "clock": "time.monotonic", "outcome": "running", "exit_code": None,
              "timed_out": False, "start_error": None, "pid": None,
              "cleanup": {"status": "running", "method": "windows job object", "active_before": None,
                          "active_after": None, "terminated": False, "detail": ""},
              "job_close": None, "retry": "never automatic", "containment": CONTAINMENT, **(extra or {})}
    _write_launcher(paths[LAUNCHER], record, create=True)  # first: from here on every failure is recorded
    handles: list = []
    job = None
    proc = None
    try:
        out = open(paths[TRANSCRIPT], "xb")
        handles.append(out)
        err = open(paths[STDERR], "xb")
        handles.append(err)
        stdin = open(stdin_path, "rb") if stdin_path else None
        if stdin:
            handles.append(stdin)
        job = Job()
        t0 = time.monotonic()
        try:
            proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=stdin if stdin else subprocess.DEVNULL, stdout=out,
                                    stderr=err, shell=False, creationflags=CREATE_SUSPENDED)
        except OSError as exc:
            record.update(outcome="start_failed", start_error=f"{type(exc).__name__}: {exc}")
            record["cleanup"].update(status="not_applicable", detail="the process never started")
        else:
            record["pid"] = proc.pid
            try:
                job.assign_and_resume(proc.pid)
            except OSError as exc:
                proc.kill()
                proc.wait(timeout=grace_seconds)
                record.update(outcome="start_failed", start_error=f"could not place the process in a job: {exc}")
                record["cleanup"].update(status="not_applicable", detail="the suspended process was killed before running")
                proc = None
        if proc is not None:
            t0 = time.monotonic()
            try:
                proc.wait(timeout=limit_seconds)
                record.update(outcome="exited", exit_code=proc.returncode)
            except subprocess.TimeoutExpired:
                record.update(outcome="timeout", timed_out=True)
            record["duration_seconds"] = round(time.monotonic() - t0, 3)
            _cleanup(job, proc, record, grace_seconds)
    except BaseException:  # the record must say what happened even for a bug in this launcher
        record.update(outcome="launcher_error", start_error=traceback.format_exc(limit=3))
        _fail_cleanup(record, proc, grace_seconds)
        raise
    finally:
        for handle in handles:
            try:
                handle.close()
            except OSError:
                pass
        record["ended_utc"] = _now()
        if job is not None:  # always try to close the job we created; this never turns the cleanup into 'confirmed'
            try:
                job.close()
                record["job_close"] = {"attempted": True, "ok": True,
                                       "note": "backup close (KILL_ON_JOB_CLOSE); it does not verify or confirm anything"}
            except OSError as exc:
                record["job_close"] = {"attempted": True, "ok": False, "error": str(exc)}
        _write_launcher(paths[LAUNCHER], record, create=False)
    return record


def _fail_cleanup(record: dict, proc, grace_seconds: float) -> None:
    """After an unexpected failure: nothing started means nothing to clean; a started process is killed directly (its own
    pid only) and the cleanup stays 'incomplete' because the job could not verify it."""
    cleanup = record["cleanup"]
    if cleanup["status"] != "running":
        return
    if proc is None:
        cleanup.update(status="not_applicable", detail="the launcher failed before any process was started")
        return
    note = ""
    try:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=grace_seconds)
            note = " The process was killed directly; its descendants, if any, were not verified."
    except Exception as exc:  # noqa: BLE001
        note = f" Killing the process directly also failed: {exc}."
    cleanup.update(status="incomplete", detail="the launcher failed before the cleanup was verified." + note)


def _cleanup(job: Job, proc, record: dict, grace_seconds: float) -> None:
    """Terminate whatever of the job is still alive and verify the job is empty. Never claims success unverified."""
    cleanup = record["cleanup"]
    try:
        cleanup["active_before"] = job.active()
        if cleanup["active_before"] > 0:
            job.terminate()
            cleanup["terminated"] = True
        deadline = time.monotonic() + grace_seconds
        while True:
            cleanup["active_after"] = job.active()
            if cleanup["active_after"] == 0 or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
    except OSError as exc:
        cleanup.update(status="incomplete", detail=f"could not query or terminate the job: {exc}")
        return
    try:
        proc.wait(timeout=grace_seconds)
    except Exception:  # noqa: BLE001 - reaping is best effort; the job count is the evidence
        pass
    if cleanup["active_after"] == 0:
        extra = " (it ended by itself but left descendants, which were terminated)" if (
            record["outcome"] == "exited" and cleanup["terminated"]) else ""
        cleanup.update(status="confirmed", detail="the job reports 0 active processes" + extra)
    else:
        cleanup.update(status="incomplete",
                       detail=f"the job still reports {cleanup['active_after']} active process(es) after {grace_seconds} s: "
                              "the cleanup is NOT confirmed; look for them by hand before the next run")


def usable(record: dict) -> bool:
    """True only for a normal exit with confirmed cleanup. Anything else needs a person to read the record."""
    return record["outcome"] == "exited" and record["exit_code"] == 0 and record["cleanup"]["status"] == "confirmed"


# ----------------------------------------------------------------------------
# The frozen client command (nothing is started here)
# ----------------------------------------------------------------------------

def claude_argv(doc: dict, claude_path: str, skills_parent: Path | str, session_id: str, *,
                extra_allowed_tools: tuple = (), extra_disallowed_tools: tuple = (), extra_args: tuple = ()) -> list[str]:
    """The argument list of PROTOCOL.md section 4, built from the pre-run sheet. No bypass flag exists in it.

    The ``extra_*`` parameters exist only for a probe that must differ from the frozen experiment (for example one more
    allowed tool, a per-session plugin, a deny rule); each use is explicit at the call site and the experiment's own
    launch (``compare_eval.py launch``) never passes any. With none given the result is exactly the frozen list."""
    perms, limits = doc["permissions"], doc["limits"]
    if perms["mode"] != "dontAsk":
        raise LaunchRefused("the frozen permission mode is dontAsk")
    argv = [claude_path, "-p", "--model", doc["client"]["model"], "--setting-sources", "project", "--strict-mcp-config",
            "--permission-mode", perms["mode"], "--allowedTools", *perms["allowed_tools"], *extra_allowed_tools,
            "--disallowedTools", *perms["disallowed_tools"], *extra_disallowed_tools, "--add-dir", str(skills_parent),
            "--output-format", "stream-json", "--verbose", "--no-session-persistence", "--session-id", session_id,
            "--max-budget-usd", str(limits["per_run_budget_usd"]), *extra_args]
    if any("bypass" in a.lower() or "dangerously" in a.lower() for a in argv):
        raise LaunchRefused("a bypass flag is not allowed")
    return argv


def check_subscription_auth(claude_path: str, timeout: float = 30.0) -> dict:
    """Run ``claude auth status`` (no session, no model) with the child environment (API-key variables removed) and keep
    ONLY non-sensitive fields: the method must be the claude.ai subscription. Nothing else from the output (account,
    organization, paths) is returned, stored or printed. If the mode cannot be established, refuse."""
    import subprocess
    env, _ = child_env()
    try:
        done = subprocess.run([claude_path, "auth", "status"], capture_output=True, timeout=timeout, shell=False, env=env)
        status = json.loads(done.stdout.decode("utf-8", "replace"))
        method, logged_in = status["authMethod"], status["loggedIn"]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        raise LaunchRefused("cannot establish the authentication mode from 'claude auth status'; not launching") from None
    if done.returncode != 0 or logged_in is not True or method != "claude.ai":
        raise LaunchRefused(f"the authentication mode is {method!r} (logged in: {logged_in}); only the claude.ai "
                            "subscription is authorized: not launching")
    return {"authMethod": method, "loggedIn": True, "subscriptionType": status.get("subscriptionType")
            if isinstance(status.get("subscriptionType"), str) else None}


def check_client_version(claude_path: str, expected: str, timeout: float = 30.0) -> str:
    """Run ``claude --version`` (no session, no model) and return the number; refuse on any difference."""
    import subprocess
    try:
        done = subprocess.run([claude_path, "--version"], capture_output=True, timeout=timeout, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LaunchRefused(f"cannot read the client version: {exc}") from None
    text = done.stdout.decode("utf-8", "replace").strip()
    found = re.match(r"^(\d+(?:\.\d+)+)\b", text)
    if done.returncode != 0 or not found:
        raise LaunchRefused(f"cannot read the client version from {text[:60]!r}")
    if found.group(1) != expected:
        raise LaunchRefused(f"the client is {found.group(1)}, the frozen version is {expected}: stop and re-probe")
    return found.group(1)
