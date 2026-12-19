"""Tests for tools/compare_launch.py with FICTITIOUS local processes (``python -c`` scripts). No Claude, no model, no
network and no budget are involved; the ``launch`` command is only exercised in its refusals and its dry run.

Windows only: the mechanism under test is a job object.
"""
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import compare_eval as ce  # noqa: E402
import compare_launch as cl  # noqa: E402

WINDOWS = sys.platform == "win32"
PY = sys.executable


def alive(pid: int) -> bool:
    import ctypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = k32.OpenProcess(0x100000, 0, pid)  # SYNCHRONIZE
    if not handle:
        return False
    try:
        return k32.WaitForSingleObject(handle, 0) == 258  # WAIT_TIMEOUT: still running
    finally:
        k32.CloseHandle(handle)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(WINDOWS, "job objects exist only on Windows")
class LaunchBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.n = 0
        self.stray = []
        self.addCleanup(self.reap)

    def reap(self):
        for pid in self.stray:
            if alive(pid):
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)

    def folder(self, name=None):
        self.n += 1
        root = self.base / (name or f"run{self.n}")
        (root / "eval").mkdir(parents=True)
        (root / "work").mkdir()
        return root

    def launch(self, code, *, root=None, limit=20, stdin=None, grace=10.0, runs_base=None, argv=None):
        root = root or self.folder()
        stdin_path = None
        if stdin is not None:
            stdin_path = root / "prompt.txt"
            stdin_path.write_bytes(stdin)
        record = cl.launch_process(argv or [PY, "-c", code], run_id=root.name, eval_dir=root / "eval", cwd=root / "work",
                                   stdin_path=stdin_path, limit_seconds=limit, grace_seconds=grace, runs_base=runs_base)
        return root, record

    def pid_file_child(self, root):
        """A script that starts a long-lived child, writes its pid, then sleeps (or exits when told)."""
        return ("import subprocess,sys,time;"
                f"c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);"
                f"open(r'{root / 'work' / 'child.pid'}','w').write(str(c.pid));"
                "{tail}")


class NormalAndFailureTest(LaunchBase):
    def test_1_a_normal_exit_keeps_output_and_is_confirmed_clean(self):
        root, r = self.launch("import sys;print('hello out');sys.stderr.write('hello err')")
        self.assertEqual((r["outcome"], r["exit_code"], r["timed_out"]), ("exited", 0, False))
        self.assertEqual(r["cleanup"]["status"], "confirmed")
        self.assertTrue(cl.usable(r))
        self.assertEqual((root / "eval" / "transcript.jsonl").read_text().strip(), "hello out")
        self.assertEqual((root / "eval" / "stderr.txt").read_text(), "hello err")
        saved = json.loads((root / "eval" / "launcher.json").read_text("utf-8"))
        self.assertEqual(saved["outcome"], "exited")
        for key in ("started_utc", "ended_utc", "duration_seconds", "clock", "argv", "cleanup", "retry", "containment"):
            self.assertIn(key, saved)
        self.assertEqual(saved["clock"], "time.monotonic")
        self.assertEqual(saved["retry"], "never automatic")
        self.assertGreaterEqual(saved["duration_seconds"], 0)

    def test_5_a_nonzero_exit_is_an_exit_not_a_timeout_and_not_usable(self):
        _, r = self.launch("import sys;print('x');sys.exit(3)")
        self.assertEqual((r["outcome"], r["exit_code"], r["timed_out"]), ("exited", 3, False))
        self.assertEqual(r["cleanup"]["status"], "confirmed")
        self.assertFalse(cl.usable(r))

    def test_4_a_failure_to_start_is_its_own_outcome_and_still_leaves_the_files(self):
        root, r = self.launch(None, argv=[str(self.base / "no-such-program.exe")])
        self.assertEqual(r["outcome"], "start_failed")
        self.assertIn("FileNotFoundError", r["start_error"])
        self.assertEqual((r["cleanup"]["status"], r["exit_code"], r["timed_out"]), ("not_applicable", None, False))
        self.assertFalse(cl.usable(r))
        for name in ("transcript.jsonl", "stderr.txt", "launcher.json"):
            self.assertTrue((root / "eval" / name).exists(), name)
        self.assertEqual(json.loads((root / "eval" / "launcher.json").read_text("utf-8"))["outcome"], "start_failed")

    def test_the_input_reaches_the_process_byte_for_byte_without_bom_or_cr(self):
        data = "línea 1\n/pmc x\n".encode("utf-8")
        root, r = self.launch("import sys;sys.stdout.buffer.write(sys.stdin.buffer.read())", stdin=data)
        self.assertEqual((root / "eval" / "transcript.jsonl").read_bytes(), data)

    def test_arguments_are_not_interpreted_by_a_shell(self):
        root, r = self.launch(None, argv=[PY, "-c", "import sys;print(sys.argv[1])", "a & b | c > d"])
        self.assertEqual((root / "eval" / "transcript.jsonl").read_text().strip(), "a & b | c > d")


class TimeoutTest(LaunchBase):
    def test_2_exceeding_the_limit_stops_the_process_and_confirms_the_cleanup(self):
        started = time.monotonic()
        root, r = self.launch("import time;time.sleep(120)", limit=1.0)
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual((r["outcome"], r["timed_out"], r["exit_code"]), ("timeout", True, None))
        # The Windows monotonic clock advances in steps of about 16 ms: a 1 s wait was measured as 0.999.
        self.assertGreaterEqual(r["duration_seconds"], 0.95)
        self.assertEqual((r["cleanup"]["status"], r["cleanup"]["active_after"], r["cleanup"]["terminated"]), ("confirmed", 0, True))
        self.assertFalse(alive(r["pid"]))
        self.assertFalse(cl.usable(r))  # a timeout is a kept, interrupted result, never reported as a clean exit

    def test_3_a_child_of_the_process_also_ends_at_the_limit(self):
        root = self.folder()
        _, r = self.launch(self.pid_file_child(root).format(tail="time.sleep(120)"), root=root, limit=2.0)
        child = int((root / "work" / "child.pid").read_text())
        self.stray.append(child)
        self.assertEqual(r["outcome"], "timeout")
        self.assertEqual(r["cleanup"]["status"], "confirmed")
        self.assertFalse(alive(child), "the descendant survived the time limit")

    def test_a_descendant_left_behind_by_a_normal_exit_is_terminated_and_reported(self):
        root = self.folder()
        _, r = self.launch(self.pid_file_child(root).format(tail="sys.exit(0)"), root=root, limit=20)
        child = int((root / "work" / "child.pid").read_text())
        self.stray.append(child)
        self.assertEqual((r["outcome"], r["exit_code"]), ("exited", 0))
        self.assertGreaterEqual(r["cleanup"]["active_before"], 1)
        self.assertTrue(r["cleanup"]["terminated"])
        self.assertEqual(r["cleanup"]["status"], "confirmed")
        self.assertIn("left descendants", r["cleanup"]["detail"])
        self.assertFalse(alive(child))

    def test_6_partial_output_is_kept_when_the_limit_stops_the_process(self):
        code = ("import sys,time;print('line one',flush=True);sys.stderr.write('warn\\n');sys.stderr.flush();"
                "print('line two',flush=True);sys.stdout.write('half a li');sys.stdout.flush();time.sleep(120)")
        root, r = self.launch(code, limit=2.0)
        self.assertEqual(r["outcome"], "timeout")
        raw = (root / "eval" / "transcript.jsonl").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(raw, b"line one\nline two\nhalf a li")
        self.assertEqual((root / "eval" / "stderr.txt").read_text().strip(), "warn")

    def test_7_a_process_that_is_not_ours_is_not_touched(self):
        foreign = subprocess.Popen([PY, "-c", "import time;time.sleep(120)"])
        self.stray.append(foreign.pid)
        decoy = subprocess.Popen([PY, "-c", "import time;time.sleep(120)"])  # same program name, also not ours
        self.stray.append(decoy.pid)
        _, r = self.launch("import time;time.sleep(120)", limit=1.0)
        self.assertEqual(r["cleanup"]["status"], "confirmed")
        time.sleep(0.3)
        self.assertIsNone(foreign.poll(), "an unrelated process was stopped")
        self.assertIsNone(decoy.poll(), "an unrelated process with the same program name was stopped")
        for process in (foreign, decoy):  # the test's own cleanup: it started them, so it ends them
            process.kill()
            process.wait()
        source = (REPO / "tools" / "compare_launch.py").read_text(encoding="utf-8")
        for forbidden in ("taskkill", "tasklist", "psutil", "pkill", "Get-Process", "Stop-Process", "wmic"):
            self.assertNotIn(forbidden, source)  # nothing is searched or closed by name


class OverwriteAndBlockTest(LaunchBase):
    def test_8_a_second_invocation_never_overwrites_the_first_runs_files(self):
        root, first = self.launch("print('first')")
        names = ("transcript.jsonl", "stderr.txt", "launcher.json")
        before = {n: sha(root / "eval" / n) for n in names}
        with self.assertRaises(cl.LaunchRefused) as ctx:
            self.launch("print('second')", root=root)
        self.assertIn("overwrite", str(ctx.exception))
        self.assertEqual({n: sha(root / "eval" / n) for n in names}, before)
        for name in names:  # each file alone is enough to refuse
            lone = self.folder()
            (lone / "eval" / name).write_bytes(b"keep")
            with self.assertRaises(cl.LaunchRefused):
                self.launch("print('x')", root=lone)
            self.assertEqual((lone / "eval" / name).read_bytes(), b"keep")
            self.assertEqual(sorted(p.name for p in (lone / "eval").iterdir()), [name])

    def test_9_an_unconfirmed_cleanup_is_reported_without_claiming_success_and_blocks_the_next_run(self):
        base = self.base / "runs"
        root = base / "r01"
        (root / "eval").mkdir(parents=True)
        (root / "work").mkdir()
        with mock.patch.object(cl.Job, "active", return_value=1):  # the job never reports empty
            _, r = self.launch("print('done')", root=root, grace=0.3, runs_base=base)
        self.assertEqual(r["outcome"], "exited")
        self.assertEqual(r["cleanup"]["status"], "incomplete")
        self.assertIn("NOT confirmed", r["cleanup"]["detail"])
        self.assertFalse(cl.usable(r))
        saved = json.loads((root / "eval" / "launcher.json").read_text("utf-8"))
        self.assertEqual(saved["cleanup"]["status"], "incomplete")
        self.assertEqual(cl.blocked_by(base), ["r01: cleanup incomplete"])
        other = base / "r02"
        (other / "eval").mkdir(parents=True)
        (other / "work").mkdir()
        with self.assertRaises(cl.LaunchRefused) as ctx:
            self.launch("print('next')", root=other, runs_base=base)
        self.assertIn("blocked", str(ctx.exception))
        self.assertEqual(list((other / "eval").iterdir()), [])  # nothing was started or created
        saved["cleanup"]["status"] = "confirmed"  # a person checked and said so
        (root / "eval" / "launcher.json").write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual(cl.blocked_by(base), [])

    def test_a_launcher_record_that_still_says_running_or_is_unreadable_also_blocks(self):
        base = self.base / "runs"
        for name, text in (("r01", json.dumps({"cleanup": {"status": "running"}})), ("r02", "not json")):
            (base / name / "eval").mkdir(parents=True)
            (base / name / "eval" / "launcher.json").write_text(text, encoding="utf-8")
        self.assertEqual(sorted(cl.blocked_by(base)), ["r01: cleanup running", "r02: launcher.json unreadable"])

    def test_bad_arguments_start_nothing(self):
        root = self.folder()
        for kwargs in ({"limit": 0}, {"limit": -1}, {"limit": True}):
            with self.subTest(kwargs), self.assertRaises(cl.LaunchRefused):
                self.launch("print(1)", root=root, **kwargs)
        with self.assertRaises(cl.LaunchRefused):
            cl.launch_process("python -c 1", run_id="x", eval_dir=root / "eval", cwd=root / "work", stdin_path=None, limit_seconds=5)
        self.assertEqual(list((root / "eval").iterdir()), [])


@unittest.skipUnless(WINDOWS, "job objects exist only on Windows")
class RecordWriteAndJobCloseTest(LaunchBase):
    """PMC-018F: safe record replacement, a job that is always closed, and resources released on failure."""

    def record(self, **over):
        base = {"schema_version": 1, "run_id": "fx", "outcome": "running",
                "cleanup": {"status": "running"}}
        base.update(over)
        return base

    def test_the_fixed_temporary_name_is_never_used_so_an_ordinary_file_with_that_name_stays_intact(self):
        root = self.folder()
        fixed = root / "eval" / "launcher.json.tmp"
        fixed.write_bytes(b"not ours")
        _, r = self.launch("print('x')", root=root)
        self.assertEqual(fixed.read_bytes(), b"not ours")
        self.assertEqual(json.loads((root / "eval" / "launcher.json").read_text("utf-8"))["outcome"], "exited")
        self.assertEqual(sorted(p.name for p in (root / "eval").iterdir()),
                         ["launcher.json", "launcher.json.tmp", "stderr.txt", "transcript.jsonl"])

    def test_a_symlink_or_hardlink_at_the_old_temporary_name_does_not_reach_the_external_file(self):
        external = self.base / "external.txt"
        external.write_bytes(b"outside the run")
        for kind in ("symlink", "hardlink"):
            with self.subTest(kind):
                root = self.folder()
                link = root / "eval" / "launcher.json.tmp"
                try:
                    if kind == "symlink":
                        link.symlink_to(external)
                    else:
                        import os
                        os.link(external, link)
                except OSError as exc:
                    self.skipTest(f"cannot create a {kind} here: {exc}")
                self.launch("print('x')", root=root)
                self.assertEqual(external.read_bytes(), b"outside the run")
                self.assertTrue(link.exists() or link.is_symlink())  # the link itself was left alone too

    def test_a_link_at_the_record_itself_is_replaced_not_followed(self):
        external = self.base / "external2.txt"
        external.write_bytes(b"outside the run")
        target = self.folder() / "eval" / "launcher.json"
        try:
            import os
            os.link(external, target)
        except OSError as exc:
            self.skipTest(f"cannot create a hardlink here: {exc}")
        cl._write_launcher(target, self.record(), create=False)
        self.assertEqual(external.read_bytes(), b"outside the run")
        self.assertEqual(json.loads(target.read_text("utf-8"))["run_id"], "fx")

    def test_a_failure_while_replacing_keeps_the_previous_record_and_removes_only_its_own_temporary(self):
        eval_dir = self.folder() / "eval"
        target = eval_dir / "launcher.json"
        cl._write_launcher(target, self.record(run_id="first"), create=True)
        before = target.read_bytes()
        bystander = eval_dir / "launcher.json.keep.tmp"
        bystander.write_bytes(b"someone else's")
        with mock.patch.object(cl.os, "replace", side_effect=OSError("replace refused")):
            with self.assertRaises(OSError):
                cl._write_launcher(target, self.record(run_id="second"), create=False)
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(bystander.read_bytes(), b"someone else's")
        self.assertEqual(sorted(p.name for p in eval_dir.iterdir()), ["launcher.json", "launcher.json.keep.tmp"])

    def test_a_failed_final_write_leaves_the_running_record_which_still_blocks_the_next_run(self):
        base = self.base / "runs"
        root = base / "r01"
        (root / "eval").mkdir(parents=True)
        (root / "work").mkdir()
        with mock.patch.object(cl.os, "replace", side_effect=OSError("replace refused")):
            with self.assertRaises(OSError):
                self.launch("print('x')", root=root, runs_base=base)
        saved = json.loads((root / "eval" / "launcher.json").read_text("utf-8"))
        self.assertEqual((saved["outcome"], saved["cleanup"]["status"]), ("running", "running"))
        self.assertEqual(cl.blocked_by(base), ["r01: cleanup running"])
        self.assertFalse(any(p.name.endswith(".tmp") for p in (root / "eval").iterdir()))

    def test_an_incomplete_cleanup_still_closes_the_job_but_stays_incomplete_and_blocking(self):
        base = self.base / "runs"
        root = base / "r01"
        (root / "eval").mkdir(parents=True)
        (root / "work").mkdir()
        closes = []
        real_close = cl.Job.close

        def spy(job):
            closes.append(job.handle is not None)
            return real_close(job)

        with mock.patch.object(cl.Job, "active", return_value=1), mock.patch.object(cl.Job, "close", spy):
            _, r = self.launch("print('x')", root=root, grace=0.3, runs_base=base)
        self.assertEqual(closes, [True])  # the close was attempted on a live handle
        self.assertEqual(r["job_close"]["ok"], True)
        self.assertEqual(r["cleanup"]["status"], "incomplete")  # the backup close did not confirm anything
        self.assertEqual(json.loads((root / "eval" / "launcher.json").read_text("utf-8"))["cleanup"]["status"], "incomplete")
        self.assertEqual(cl.blocked_by(base), ["r01: cleanup incomplete"])

    def test_a_failing_job_close_is_recorded_and_does_not_confirm_the_cleanup(self):
        with mock.patch.object(cl.Job, "active", return_value=1), \
                mock.patch.object(cl.Job, "close", side_effect=OSError("close refused")):
            _, r = self.launch("print('x')", grace=0.3)
        self.assertEqual((r["job_close"]["ok"], r["cleanup"]["status"]), (False, "incomplete"))
        self.assertIn("close refused", r["job_close"]["error"])

    def test_an_exception_after_the_job_exists_attempts_the_close_and_records_the_failure(self):
        root = self.folder()
        closes = []
        real_close = cl.Job.close
        with mock.patch.object(cl.Job, "close", lambda job: (closes.append(1), real_close(job))[1]), \
                mock.patch("subprocess.Popen", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.launch("print('x')", root=root)
        self.assertEqual(closes, [1])
        saved = json.loads((root / "eval" / "launcher.json").read_text("utf-8"))
        self.assertEqual(saved["outcome"], "launcher_error")
        self.assertIn("boom", saved["start_error"])
        self.assertEqual(saved["cleanup"]["status"], "not_applicable")  # nothing had started
        self.assertEqual(saved["job_close"]["ok"], True)
        self.assertFalse(cl.usable(saved))

    def test_an_exception_after_the_process_started_kills_it_closes_the_job_and_stays_incomplete(self):
        base = self.base / "runs"
        root = base / "r01"
        (root / "eval").mkdir(parents=True)
        (root / "work").mkdir()
        started = []
        real_popen = subprocess.Popen

        def tracking(*args, **kwargs):
            proc = real_popen(*args, **kwargs)
            started.append(proc)
            return proc

        with mock.patch("subprocess.Popen", tracking), \
                mock.patch.object(cl.Job, "assign_and_resume", side_effect=RuntimeError("assign bug")):
            with self.assertRaises(RuntimeError):
                self.launch("import time;time.sleep(120)", root=root, runs_base=base)
        self.assertFalse(alive(started[0].pid), "the unmanaged process was left running")
        saved = json.loads((root / "eval" / "launcher.json").read_text("utf-8"))
        self.assertEqual((saved["outcome"], saved["cleanup"]["status"]), ("launcher_error", "incomplete"))
        self.assertIn("killed directly", saved["cleanup"]["detail"])
        self.assertTrue(saved["job_close"]["ok"])
        self.assertEqual(cl.blocked_by(base), ["r01: cleanup incomplete"])
        started[0].wait()

    def test_a_job_that_cannot_be_prepared_does_not_leak_its_handle(self):
        closed = []
        real_close = cl.Job.close

        def spy(job):
            closed.append(job.handle is not None)
            return real_close(job)

        with mock.patch.object(cl._k32, "SetInformationJobObject", return_value=0), mock.patch.object(cl.Job, "close", spy):
            with self.assertRaises(OSError):
                cl.Job()
        self.assertEqual(closed, [True])

    def test_a_failure_opening_files_closes_the_ones_already_open_and_is_recorded(self):
        for failing in ("stderr.txt", "input"):
            with self.subTest(failing):
                root = self.folder()
                (root / "prompt.txt").write_bytes(b"in")
                opened = []
                real_open = open

                def fake_open(path, mode="r", *a, **k):
                    name = Path(path).name
                    if (failing == "stderr.txt" and name == "stderr.txt") or (failing == "input" and name == "prompt.txt"):
                        raise OSError(f"cannot open {name}")
                    handle = real_open(path, mode, *a, **k)
                    opened.append(handle)
                    return handle

                with mock.patch.object(cl, "open", fake_open, create=True):
                    with self.assertRaises(OSError):
                        cl.launch_process([PY, "-c", "print(1)"], run_id=root.name, eval_dir=root / "eval", cwd=root / "work",
                                          stdin_path=root / "prompt.txt", limit_seconds=5)
                self.assertTrue(opened and all(h.closed for h in opened), "a handle was left open")
                saved = json.loads((root / "eval" / "launcher.json").read_text("utf-8"))
                self.assertEqual(saved["outcome"], "launcher_error")
                self.assertIn("cannot open", saved["start_error"])
                self.assertFalse(cl.usable(saved))
                self.assertTrue((root / "eval" / "transcript.jsonl").exists())  # partial records are kept


class FrozenCommandTest(unittest.TestCase):
    def test_the_argument_list_is_the_frozen_one_and_has_no_bypass(self):
        from compare_preflight import load
        doc = load()
        argv = cl.claude_argv(doc, "claude", "SKILLS", "GUID")
        text = " ".join(argv)
        self.assertIn("--permission-mode dontAsk --allowedTools Read Edit Write Glob Grep Bash PowerShell Skill "
                      "--disallowedTools WebFetch WebSearch --add-dir SKILLS --output-format stream-json --verbose "
                      "--no-session-persistence --session-id GUID --max-budget-usd 5", text)
        for needle in ("--model claude-opus-5-5", "--setting-sources project", "--strict-mcp-config", " -p "):
            self.assertIn(needle, " " + text + " ")
        self.assertNotIn("bypass", text.lower())
        self.assertNotIn("dangerously", text.lower())
        bad = json.loads(json.dumps(doc))
        bad["permissions"]["mode"] = "bypassPermissions"
        with self.assertRaises(cl.LaunchRefused):
            cl.claude_argv(bad, "claude", "S", "G")

    def test_the_probe_extras_are_explicit_leave_the_frozen_list_untouched_and_never_allow_bypass(self):
        from compare_preflight import load
        doc = load()
        frozen = cl.claude_argv(doc, "claude", "SKILLS", "GUID")
        self.assertEqual(cl.claude_argv(doc, "claude", "SKILLS", "GUID", extra_allowed_tools=(), extra_disallowed_tools=(),
                                        extra_args=()), frozen)
        self.assertNotIn("Agent", frozen)
        self.assertNotIn("--plugin-dir", frozen)
        probe = cl.claude_argv(doc, "claude", "SKILLS", "GUID", extra_allowed_tools=("Agent",),
                               extra_disallowed_tools=("Bash(git commit:*)",),
                               extra_args=("--plugin-dir", "PLUGIN", "--append-system-prompt-file", "RULES"))
        text = " ".join(probe)
        self.assertIn("--allowedTools Read Edit Write Glob Grep Bash PowerShell Skill Agent --disallowedTools "
                      "WebFetch WebSearch Bash(git commit:*) --add-dir SKILLS", text)
        self.assertTrue(text.endswith("--max-budget-usd 5 --plugin-dir PLUGIN --append-system-prompt-file RULES"))
        for bad in (("--dangerously-skip-permissions",), ("--permission-mode", "bypassPermissions")):
            with self.assertRaises(cl.LaunchRefused):
                cl.claude_argv(doc, "claude", "S", "G", extra_args=bad)
        with self.assertRaises(cl.LaunchRefused):
            cl.claude_argv(doc, "claude", "S", "G", extra_allowed_tools=("Bash(bypass:*)",))
        # the experiment's own command never passes extras
        source = (REPO / "tools" / "compare_eval.py").read_text(encoding="utf-8")
        self.assertNotIn("extra_allowed_tools", source)
        self.assertNotIn("extra_args", source)

    def test_the_child_environment_drops_what_a_parent_session_exports(self):
        env, removed = cl.child_env({"PATH": "p", "CLAUDECODE": "1", "claude_x": "1", "ANTHROPIC_API_KEY": "secret", "HOME": "h"})
        self.assertEqual(env, {"PATH": "p", "HOME": "h"})
        self.assertEqual(removed, ["ANTHROPIC_API_KEY", "CLAUDECODE", "claude_x"])
        self.assertNotIn("secret", json.dumps(removed))  # names only, never values

    @unittest.skipUnless(WINDOWS, "uses a .cmd stand-in")
    def test_the_version_check_refuses_any_difference_and_never_starts_a_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            for text, ok in (("2.1.318 (Claude Code)", True), ("2.1.999 (Claude Code)", False), ("garbage", False)):
                fake = Path(tmp) / "fake.cmd"
                fake.write_text(f"@echo off\necho {text}\n", encoding="ascii")
                if ok:
                    self.assertEqual(cl.check_client_version(str(fake), "2.1.318"), "2.1.318")
                else:
                    with self.assertRaises(cl.LaunchRefused):
                        cl.check_client_version(str(fake), "2.1.318")


@unittest.skipUnless(WINDOWS, "uses a .cmd stand-in")
class SubscriptionAuthTest(unittest.TestCase):
    """The authentication mode comes from non-sensitive status fields only; nothing here starts a session."""

    def fake(self, tmp, payload, code=0):
        script = Path(tmp) / "fake.cmd"
        lines = ["@echo off"] + [f"echo {line}" for line in payload.splitlines()] + [f"exit /b {code}"]
        script.write_text("\n".join(lines) + "\n", encoding="ascii")
        return str(script)

    def test_only_the_claude_ai_subscription_is_accepted_and_nothing_sensitive_is_returned(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok = self.fake(tmp, '{"loggedIn": true, "authMethod": "claude.ai", "email": "secret@example.invalid", '
                                '"orgName": "secret-org", "subscriptionType": "pro"}')
            result = cl.check_subscription_auth(ok)
            self.assertEqual(result, {"authMethod": "claude.ai", "loggedIn": True, "subscriptionType": "pro"})
            self.assertNotIn("secret", json.dumps(result))

    def test_any_other_mode_or_an_unreadable_status_refuses_to_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            for label, payload, code in (
                    ("api key", '{"loggedIn": true, "authMethod": "api_key"}', 0),
                    ("console", '{"loggedIn": true, "authMethod": "console"}', 0),
                    ("not logged in", '{"loggedIn": false, "authMethod": "claude.ai"}', 0),
                    ("failed exit", '{"loggedIn": true, "authMethod": "claude.ai"}', 1),
                    ("no method", '{"loggedIn": true}', 0),
                    ("garbage", "this is not json", 0)):
                with self.subTest(label), self.assertRaises(cl.LaunchRefused):
                    cl.check_subscription_auth(self.fake(tmp, payload, code))
        with self.assertRaises(cl.LaunchRefused):
            cl.check_subscription_auth(str(Path(tmp) / "missing.cmd"))

    def test_the_status_check_runs_without_api_key_variables(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "probe.cmd"
            script.write_text('@echo off\nif defined ANTHROPIC_API_KEY (echo {"loggedIn": true, "authMethod": "api_key"}) '
                              'else (echo {"loggedIn": true, "authMethod": "claude.ai"})\n', encoding="ascii")
            with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "fixture-not-a-key"}):
                self.assertEqual(cl.check_subscription_auth(str(script))["authMethod"], "claude.ai")


class CommandTest(unittest.TestCase):
    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ce.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def setUp(self):
        # Nothing in this class may reach the real client: the launcher, the client lookup, the version check and the
        # sign-in check are replaced for every test, whatever the stored sheet authorizes.
        def must_not_run(*args, **kwargs):
            raise AssertionError("the real client must never be reached from a test")

        for name in ("launch_process", "check_client_version", "check_subscription_auth"):
            patcher = mock.patch.object(ce.launch, name, must_not_run)
            patcher.start()
            self.addCleanup(patcher.stop)
        which = mock.patch.object(ce.shutil, "which", return_value=None)
        which.start()
        self.addCleanup(which.stop)

    def test_launch_is_refused_for_runs_that_are_not_authorized_and_creates_nothing(self):
        # A controlled sheet authorizes r01-r06 only; r07, r12 and the replacement ids are outside it. The refusal comes
        # before the client is looked for, and the stored sheet (whose scope the owner changes) is not read for this.
        import test_compare_screen as fx
        sheet = fx.controlled_sheet(fx.FIRST_SIX, pending=["authorize the rest"])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ce.preflight, "load", return_value=sheet):
            for run in ("r07", "r12", "r01-R1", "r04-R2"):
                with self.subTest(run):
                    code, _, err = self.cli("launch", "--run", run, "--base", Path(tmp) / "runs")
                    self.assertEqual(code, 2)
                    self.assertIn("not authorized to launch", err)
                    self.assertFalse((Path(tmp) / "runs").exists())

    def test_an_authorized_run_still_cannot_start_the_client_from_a_test(self):
        # With r07 authorized in a controlled sheet the launch gets as far as the client lookup, which finds nothing.
        import test_compare_screen as fx
        sheet = fx.controlled_sheet([f"r{i:02d}" for i in range(1, 13)])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ce.preflight, "load", return_value=sheet):
            code, _, err = self.cli("launch", "--run", "r07", "--base", Path(tmp) / "runs")
            self.assertEqual(code, 2)
            self.assertIn("client was not found", err)
            self.assertFalse((Path(tmp) / "runs").exists())

    def test_the_dry_run_starts_and_prepares_nothing_and_one_run_per_invocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = self.cli("launch", "--run", "r02", "--base", Path(tmp) / "runs", "--dry-run")
            self.assertEqual(code, 0)
            shown = json.loads(out)
            self.assertFalse(shown["started"])
            self.assertEqual((shown["case"], shown["treatment"], shown["limit_seconds"]), ("duration-parser", "B", 1200))
            self.assertFalse((Path(tmp) / "runs").exists())
        self.assertEqual(self.cli("launch", "--run", "r99", "--base", "x", "--dry-run")[0], 2)
        self.assertEqual(self.cli("launch", "--run", "r01", "--base", "x", "--dry-run", "--limit-seconds", "99999")[0], 2)
        self.assertEqual(self.cli("launch", "--run", "r01", "--base", "x", "--dry-run", "--limit-seconds", "0")[0], 2)

    def test_there_is_no_batch_mode_and_no_automatic_retry(self):
        source = (REPO / "tools" / "compare_launch.py").read_text(encoding="utf-8") + (REPO / "tools" / "compare_eval.py").read_text(encoding="utf-8")
        parser = ce.build_parser()
        launch_args = [a.dest for sub in parser._subparsers._group_actions for a in sub.choices["launch"]._actions]
        for name in ("all", "batch", "retry", "repeat", "schedule"):
            self.assertNotIn(name, launch_args)
        self.assertNotIn("while True", source.split("def _cleanup")[0].split("def launch_process")[1])


@unittest.skipUnless(WINDOWS, "job objects exist only on Windows")
class RecordIntegrationTest(LaunchBase):
    def check_file(self):
        run = {r["run_id"]: r for r in ce.build_schedule()["runs"]}["r05"]
        path = self.base / "check.json"
        path.write_text(json.dumps({"case_id": run["case_id"], "criteria": {"AC1": {"status": "fail", "detail": "x"}},
                                    "scope": {"outside": []}, "primary": {"met": 0, "failed": 1, "not_assessed": 0, "total": 1}}))
        return path

    def test_a_time_stop_becomes_a_kept_interrupted_result_never_an_invalid_run(self):
        root, r = self.launch("import time;print('partial',flush=True);time.sleep(120)", limit=1.0)
        launcher = root / "eval" / "launcher.json"
        record = ce.record_template("r05", self.check_file(), launcher_path=launcher)
        self.assertEqual(record["interruption"]["kind"], "time")
        self.assertIn("cleanup confirmed", record["interruption"]["observed"])
        self.assertNotIn("status", record)  # valid by default
        self.assertNotIn("invalidation", record)
        self.assertNotIn("elapsed_seconds", record)  # elapsed only for a run that ran to completion
        self.assertEqual(record["started_at"], r["started_utc"])

    def test_a_normal_exit_records_the_elapsed_time_and_a_failed_start_is_not_recorded_as_a_run(self):
        _, r = self.launch("print(1)")
        done = ce.record_template("r05", self.check_file(), launcher_path=Path(r["stdout"]).parent / "launcher.json")
        self.assertEqual(done["elapsed_seconds"], r["duration_seconds"])
        self.assertNotIn("interruption", done)
        _, bad = self.launch(None, argv=[str(self.base / "nope.exe")])
        with self.assertRaises(ce.UsageError) as ctx:
            ce.record_template("r05", self.check_file(), launcher_path=Path(bad["stdout"]).parent / "launcher.json")
        self.assertIn("launcher_fault", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
