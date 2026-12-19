"""Behavior tests for tools/runstate.py.

Everything runs in temporary directories with fictitious files. They check the bookkeeping rules of the
record (transitions, baselines, reconciliation, refusals, atomic writes). They do NOT show that an executor
is alive or finished, that a check was really run, or that a model follows the instructions around the tool.
"""
import contextlib
import copy
import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import runstate  # noqa: E402


def cli(*argv):
    """Run the CLI in-process. Returns (exit code, parsed JSON or raw text)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = runstate.main([str(a) for a in argv])
    text = out.getvalue()
    try:
        return code, json.loads(text)
    except ValueError:
        return code, text


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="runstate-test-")))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "work"
        self.root.mkdir()
        self.rec = self.tmp / "records" / "run.json"
        self.rec.parent.mkdir()

    # helpers
    def write(self, rel, content="alpha\n", mtime=None):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        data = content if isinstance(content, bytes) else content.encode()
        path.write_bytes(data)
        if mtime is not None:
            os.utime(path, ns=(mtime, mtime))
        return path

    def init(self):
        code, out = cli("init", "--record", self.rec, "--root", self.root, "--persist")
        self.assertEqual(code, 0, out)

    def add(self, task_id, *files, description="fictitious task"):
        args = ["add-task", "--record", self.rec, "--id", task_id, "--description", description]
        for f in files:
            args += ["--file", f]
        return cli(*args)

    def launch(self, task_id):
        return cli("launch", "--record", self.rec, "--id", task_id)

    def trans(self, task_id, to, note="declared by the test"):
        return cli("transition", "--record", self.rec, "--id", task_id, "--to", to, "--note", note)

    def confirm(self, task_id, method="read the executor's final message", reference="msg-1 in the session"):
        return cli("confirm-end", "--record", self.rec, "--id", task_id, "--method", method, "--reference", reference)

    def inspections(self, items, name="inspections.json"):
        path = self.tmp / name
        path.write_text(json.dumps(items), encoding="utf-8")
        return path

    def insp(self, path, declared, ref="check c1 in the evidence record"):
        return {"path": path, "declared": declared, "method": "read the file against the criteria",
                "result": "as expected", "reference": ref}

    def reconcile(self, task_id, items):
        return cli("reconcile", "--record", self.rec, "--id", task_id, "--inspections", self.inspections(items))

    def status(self):
        return cli("reconciliation-status", "--record", self.rec)

    def record(self):
        return json.loads(self.rec.read_text(encoding="utf-8"))

    def raw(self):
        return self.rec.read_bytes()

    def put(self, record):
        self.rec.write_text(json.dumps(record, indent=2), encoding="utf-8")

    def to_end_reported(self, task_id, *files):
        self.add(task_id, *files)
        self.launch(task_id)
        self.trans(task_id, "end_reported")
        self.confirm(task_id)

    def listing(self):
        return sorted(p.name for p in self.rec.parent.iterdir())


class TransitionTable(Base):
    def task(self, state):
        return {"state": state, "history": []}

    def test_every_pair_outside_the_table_is_refused(self):
        for source in runstate.STATES:
            for target in runstate.STATES:
                if target in runstate.TRANSITIONS[source]:
                    continue
                with self.subTest(source=source, target=target):
                    with self.assertRaises(runstate.Refused):
                        runstate.move(self.task(source), target, "note")

    def test_every_pair_in_the_table_is_accepted_by_move(self):
        for source, targets in runstate.TRANSITIONS.items():
            for target in targets:
                with self.subTest(source=source, target=target):
                    task = self.task(source)
                    runstate.move(task, target, "note")
                    self.assertEqual(task["state"], target)

    def test_table_has_exactly_the_six_states_and_no_reconciled_exit(self):
        self.assertEqual(set(runstate.STATES), set(runstate.TRANSITIONS))
        self.assertEqual(runstate.TRANSITIONS["reconciled"], ("reconciled",))

    def test_normal_path_and_refused_shortcuts(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        self.assertEqual(self.trans("t1", "end_reported")[0], 1)  # pending -> end_reported
        self.assertEqual(self.launch("t1")[0], 0)
        self.assertEqual(self.launch("t1")[0], 1)  # the baseline is immutable: no second launch
        self.assertEqual(self.trans("t1", "pending")[0], 1)  # launched work never returns to pending
        code, _ = cli("transition", "--record", self.rec, "--id", "t1", "--to", "reconciled", "--note", "x")
        self.assertEqual(code, 2)  # not selectable by `transition`
        self.assertEqual(self.trans("t1", "end_reported")[0], 0)

    def test_blocked_never_launched_returns_to_pending_only(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        self.assertEqual(self.trans("t1", "blocked")[0], 0)
        self.assertEqual(self.trans("t1", "unknown")[0], 1)
        self.assertEqual(self.trans("t1", "end_reported")[0], 1)
        self.assertEqual(self.trans("t1", "pending")[0], 0)


class Baseline(Base):
    def test_baseline_records_absent_and_file_with_size_and_sha256(self):
        self.init()
        self.write("present.txt", "hello")
        self.add("t1", "present.txt", "missing.txt")
        self.launch("t1")
        base = self.record()["tasks"][0]["baseline"]
        self.assertEqual(base["missing.txt"], {"state": "absent"})
        self.assertEqual(base["present.txt"], {"state": "file", "size": 5,
                                               "sha256": hashlib.sha256(b"hello").hexdigest()})

    def test_baseline_is_not_replaced_by_later_commands(self):
        self.init()
        self.write("a.txt", "v1")
        self.add("t1", "a.txt")
        self.launch("t1")
        before = self.record()["tasks"][0]["baseline"]
        self.write("a.txt", "v2")
        self.trans("t1", "end_reported")
        self.assertEqual(self.record()["tasks"][0]["baseline"], before)

    def test_same_timestamp_different_content_is_modified(self):
        self.init()
        stamp = 1_700_000_000_000_000_000
        self.write("a.txt", "AAAA", mtime=stamp)
        self.add("t1", "a.txt")
        self.launch("t1")
        self.write("a.txt", "BBBB", mtime=stamp)
        code, out = cli("compare", "--record", self.rec, "--id", "t1")
        self.assertEqual(out["files"]["a.txt"]["comparison"], "modified")

    def test_different_timestamp_same_content_is_unchanged(self):
        self.init()
        self.write("a.txt", "AAAA", mtime=1_700_000_000_000_000_000)
        self.add("t1", "a.txt")
        self.launch("t1")
        os.utime(self.root / "a.txt", ns=(1_800_000_000_000_000_000,) * 2)
        _, out = cli("compare", "--record", self.rec, "--id", "t1")
        self.assertEqual(out["files"]["a.txt"]["comparison"], "unchanged")

    def test_created_deleted_and_absent_both_ways(self):
        self.init()
        self.write("gone.txt", "x")
        self.add("t1", "gone.txt", "new.txt", "never.txt")
        self.launch("t1")
        (self.root / "gone.txt").unlink()
        self.write("new.txt", "n")
        _, out = cli("compare", "--record", self.rec, "--id", "t1")
        got = {k: v["comparison"] for k, v in out["files"].items()}
        self.assertEqual(got, {"gone.txt": "deleted", "new.txt": "created", "never.txt": "unchanged"})

    def test_truncation_is_modified_and_not_called_partial(self):
        self.init()
        self.write("a.txt", "0123456789" * 100)
        self.add("t1", "a.txt")
        self.launch("t1")
        self.write("a.txt", "01234")
        code, out = cli("compare", "--record", self.rec, "--id", "t1")
        self.assertEqual(out["files"]["a.txt"]["comparison"], "modified")
        self.assertNotIn("partial", json.dumps(out).replace("Mechanical comparison only. A modified file may be "
                                                            "correct, defective or partial", ""))

    def test_too_large_is_not_inspected_and_never_equal_or_absent(self):
        self.init()
        self.write("big.bin", b"x" * 100)
        self.add("t1", "big.bin")
        with mock.patch.object(runstate, "MAX_FILE_BYTES", 50):
            self.launch("t1")
            base = self.record()["tasks"][0]["baseline"]["big.bin"]
            self.assertEqual(base["state"], "not_inspected")
            _, out = cli("compare", "--record", self.rec, "--id", "t1")
        self.assertEqual(out["files"]["big.bin"]["comparison"], "not_inspected")
        # now it can be read, but the baseline cannot be compared: still not equal, still not absent
        _, out = cli("compare", "--record", self.rec, "--id", "t1")
        self.assertEqual(out["files"]["big.bin"]["comparison"], "not_inspected")

    def test_launch_warns_about_uninspectable_files(self):
        self.init()
        self.write("big.bin", b"x" * 100)
        self.add("t1", "big.bin")
        with mock.patch.object(runstate, "MAX_FILE_BYTES", 50):
            _, out = self.launch("t1")
        self.assertEqual(out["not_inspected_at_launch"], ["big.bin"])
        self.assertIn("warning", out)

    def test_read_failure_is_not_inspected(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        with mock.patch.object(runstate, "_open_binary", side_effect=PermissionError("denied")):
            self.launch("t1")
        self.assertEqual(self.record()["tasks"][0]["baseline"]["a.txt"]["state"], "not_inspected")

    def test_file_that_grows_while_hashed_is_not_inspected(self):
        path = self.write("a.txt", "abc")
        real = runstate._open_binary

        def growing(p):
            handle = real(p)
            with open(p, "ab") as extra:
                extra.write(b"more")
            return handle

        with mock.patch.object(runstate, "_open_binary", growing):
            result = runstate.fingerprint(self.root, "a.txt")
        self.assertEqual(result["state"], "not_inspected")
        self.assertTrue(path.exists())

    def test_directory_where_a_file_is_declared_is_not_inspected_and_not_opened(self):
        (self.root / "d").mkdir()
        with mock.patch.object(runstate, "_open_binary", side_effect=AssertionError("must not open")):
            self.assertEqual(runstate.fingerprint(self.root, "d")["state"], "not_inspected")

    def test_only_declared_paths_are_inspected(self):
        self.init()
        self.write("a.txt")
        self.write("other/b.txt")
        self.add("t1", "a.txt")
        seen = []
        real = runstate.fingerprint

        def spy(root, rel):
            seen.append(rel)
            return real(root, rel)

        with mock.patch.object(runstate, "fingerprint", spy):
            self.launch("t1")
            self.status()
        self.assertEqual(set(seen), {"a.txt"})


class Reconciliation(Base):
    def test_complete_reconciliation_is_reported_with_the_acceptance_caveat(self):
        self.init()
        self.write("a.txt", "v1")
        self.write("b.txt", "v1")
        self.add("t1", "a.txt", "b.txt")
        self.launch("t1")
        self.write("a.txt", "v2")
        self.trans("t1", "end_reported")
        self.confirm("t1")
        code, _ = self.reconcile("t1", [self.insp("a.txt", "changed"), self.insp("b.txt", "unchanged")])
        self.assertEqual(code, 0)
        code, out = self.status()
        self.assertEqual(code, 0)
        self.assertTrue(out["all_launched_reconciled_and_current"])
        self.assertEqual(out["groups"]["reconciled_current"], ["t1"])
        self.assertIn("does not mean mission accepted", out["statement"])

    def test_incomplete_inspections_are_refused_and_write_nothing(self):
        self.init()
        self.write("a.txt")
        self.write("b.txt")
        self.to_end_reported("t1", "a.txt", "b.txt")
        before = self.raw()
        code, out = self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        self.assertEqual(code, 1)
        self.assertIn("missing: b.txt", out["refused"])
        code, out = self.reconcile("t1", [self.insp("a.txt", "unchanged"), self.insp("b.txt", "unchanged"),
                                          self.insp("c.txt", "unchanged")])
        self.assertEqual(code, 1)
        self.assertEqual(self.raw(), before)

    def test_empty_reference_method_or_result_is_refused(self):
        self.init()
        self.write("a.txt")
        self.to_end_reported("t1", "a.txt")
        for field in ("reference", "method", "result"):
            item = self.insp("a.txt", "unchanged")
            item[field] = "  "
            with self.subTest(field=field):
                self.assertEqual(self.reconcile("t1", [item])[0], 1)
        self.assertEqual(self.record()["tasks"][0]["state"], "end_reported")

    def test_declared_unchanged_for_a_modified_file_is_refused(self):
        self.init()
        self.write("a.txt", "v1")
        self.add("t1", "a.txt")
        self.launch("t1")
        self.write("a.txt", "v2")
        self.trans("t1", "end_reported")
        self.confirm("t1")
        code, out = self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        self.assertEqual(code, 1)
        self.assertIn("contradicts", out["refused"])

    def test_declared_changed_for_an_identical_file_is_refused(self):
        self.init()
        self.write("a.txt", "v1")
        self.to_end_reported("t1", "a.txt")
        code, out = self.reconcile("t1", [self.insp("a.txt", "changed")])
        self.assertEqual(code, 1)
        self.assertIn("contradicts", out["refused"])

    def test_file_that_cannot_be_inspected_blocks_reconciliation(self):
        self.init()
        self.write("a.txt")
        self.to_end_reported("t1", "a.txt")
        with mock.patch.object(runstate, "_open_binary", side_effect=OSError("boom")):
            code, out = self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        self.assertEqual(code, 1)
        self.assertIn("could not inspect", out["refused"])

    def test_stale_reconciliation_is_reported_and_not_repaired(self):
        self.init()
        self.write("a.txt", "v1")
        self.to_end_reported("t1", "a.txt")
        self.assertEqual(self.reconcile("t1", [self.insp("a.txt", "unchanged")])[0], 0)
        self.write("a.txt", "edited later")
        before = self.raw()
        code, out = self.status()
        self.assertEqual(code, 1)
        self.assertFalse(out["all_launched_reconciled_and_current"])
        self.assertEqual(out["groups"]["reconciled_stale"], ["t1"])
        self.assertEqual(out["tasks"][0]["changed_since_reconciliation"], ["a.txt"])
        self.assertEqual(self.raw(), before)  # nothing repaired or rewritten
        # an explicit new reconciliation is the way back, and the old one stays in the history
        self.assertEqual(self.reconcile("t1", [self.insp("a.txt", "changed")])[0], 0)
        self.assertEqual(self.status()[0], 0)
        self.assertEqual(len(self.record()["tasks"][0]["reconciliations"]), 2)

    def test_stale_when_the_file_becomes_unreadable(self):
        self.init()
        self.write("a.txt")
        self.to_end_reported("t1", "a.txt")
        self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        with mock.patch.object(runstate, "_open_binary", side_effect=OSError("boom")):
            code, out = self.status()
        self.assertEqual(code, 1)
        self.assertEqual(out["groups"]["reconciled_stale"], ["t1"])

    def test_unknown_end_prevents_reconciliation_even_through_blocked(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        self.launch("t1")
        items = [self.insp("a.txt", "unchanged")]
        self.assertEqual(self.reconcile("t1", items)[0], 1)  # launched, end not declared
        self.trans("t1", "unknown")
        self.assertEqual(self.reconcile("t1", items)[0], 1)
        self.trans("t1", "blocked")
        self.assertEqual(self.reconcile("t1", items)[0], 1)
        self.trans("t1", "unknown")  # unblocking an unconfirmed end returns to unknown
        self.trans("t1", "end_reported")  # a report is a claim, not a confirmation
        code, out = self.reconcile("t1", items)
        self.assertEqual(code, 1)
        self.assertIn("not confirmed", out["refused"])
        self.assertEqual(self.record()["tasks"][0]["state"], "end_reported")

    def test_blocked_does_not_hide_the_unknown_end(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        self.launch("t1")
        self.trans("t1", "blocked")
        _, out = self.status()
        task = out["tasks"][0]
        self.assertEqual(task["end"], "unknown")
        self.assertIn("NOT SAFE to reassign", task["reassignment"])
        self.assertTrue(any("do not reassign" in item for item in out["open_items"]))
        self.assertEqual(self.trans("t1", "end_reported")[0], 1)  # blocked -> end_reported needs a declared end

    def test_blocked_with_a_declared_end_can_return_to_end_reported(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        self.launch("t1")
        self.confirm("t1")
        self.trans("t1", "blocked")
        self.assertEqual(self.trans("t1", "unknown")[0], 1)
        self.assertEqual(self.trans("t1", "end_reported")[0], 0)
        self.assertEqual(self.reconcile("t1", [self.insp("a.txt", "unchanged")])[0], 0)

    def test_confirm_end_needs_launch_method_and_reference_and_is_single(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        self.assertEqual(self.confirm("t1")[0], 1)  # never launched
        self.launch("t1")
        self.assertEqual(self.confirm("t1", method=" ")[0], 1)
        self.assertEqual(self.confirm("t1", reference="")[0], 1)
        self.assertEqual(self.confirm("t1")[0], 0)
        self.assertEqual(self.confirm("t1")[0], 1)
        self.assertEqual(self.trans("t1", "unknown")[0], 1)  # an end was declared

    def test_pending_tasks_are_shown_and_do_not_count_as_launched(self):
        self.init()
        self.write("a.txt")
        self.write("b.txt")
        self.to_end_reported("t1", "a.txt")
        self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        self.add("t2", "b.txt")
        code, out = self.status()
        self.assertEqual(out["groups"]["pending_not_launched"], ["t2"])
        self.assertTrue(out["all_launched_reconciled_and_current"])
        self.assertEqual(code, 0)
        self.assertTrue(any(i.startswith("t2: pending") for i in out["open_items"]))

    def test_blocked_and_open_items_are_not_hidden_behind_the_boolean(self):
        self.init()
        for name in ("a", "b", "c"):
            self.write(name + ".txt")
        self.to_end_reported("t1", "a.txt")
        self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        self.add("t2", "b.txt")
        self.launch("t2")
        self.trans("t2", "blocked")
        self.add("t3", "c.txt")
        self.launch("t3")
        self.confirm("t3")
        code, out = self.status()
        self.assertEqual(code, 1)
        self.assertFalse(out["all_launched_reconciled_and_current"])
        self.assertEqual(out["groups"]["blocked"], ["t2"])
        self.assertEqual(out["groups"]["awaiting_reconciliation"], ["t3"])
        self.assertEqual(len(out["open_items"]), 2)

    def test_empty_record_does_not_report_a_favorable_result(self):
        self.init()
        code, out = self.status()
        self.assertEqual(code, 1)
        self.assertTrue(out["no_launched_task_recorded"])
        self.assertFalse(out["all_launched_reconciled_and_current"])

    def test_text_format_states_the_caveat(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        self.launch("t1")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            runstate.main(["reconciliation-status", "--record", str(self.rec), "--format", "text"])
        text = out.getvalue()
        self.assertIn("all launched tasks reconciled and current: NO", text)
        self.assertIn("Reconciliation complete does not mean mission accepted.", text)


class Refusals(Base):
    def test_paths_outside_the_root_or_malformed(self):
        self.init()
        bad = ["../x.txt", "a/../../x.txt", "/abs.txt", "C:\\abs.txt", "C:rel.txt", "//server/share/x", "a//b",
               "./a.txt", "a/./b", "dir/", "nul.txt", "a:stream", "trail.", "space ", "", "a\x00b"]
        for item in bad:
            with self.subTest(path=item):
                code, _ = self.add("t" + str(abs(hash(item)) % 10000), item)
                self.assertEqual(code, 1)
        self.assertEqual(self.record()["tasks"], [])

    def test_sensitive_names_are_refused(self):
        self.init()
        for item in (".env", "a/.env.local", "x.pem", "keys/id_rsa", "my-secret.txt", "creds/credentials.json",
                     ".ssh/config", "terraform.tfstate", "app.tfvars", "service-account.json"):
            with self.subTest(path=item):
                self.assertEqual(self.add("tx", item)[0], 1)

    def test_doctor_patterns_are_covered(self):
        import doctor
        for pattern in doctor.SENSITIVE_PATTERNS:  # semantic coverage: a name built from each pattern is refused
            sample = pattern.replace("*", "x")
            with self.subTest(pattern=pattern):
                self.assertTrue(runstate.is_sensitive_name(sample), sample)

    def test_duplicates_equivalent_on_this_host(self):
        self.init()
        self.assertEqual(self.add("t1", "a.txt", "a.txt")[0], 1)
        self.assertEqual(self.add("t1", "d/a.txt", "d\\a.txt")[0], 1)
        if os.path.normcase("A") != "A":  # case-insensitive host
            self.assertEqual(self.add("t1", "A.txt", "a.TXT")[0], 1)

    def test_task_needs_files_valid_id_and_unique_id(self):
        self.init()
        self.assertEqual(self.add("t1")[0], 1)
        self.assertEqual(self.add("bad id", "a.txt")[0], 1)
        self.assertEqual(self.add("t1", "a.txt")[0], 0)
        self.assertEqual(self.add("T1", "b.txt")[0], 1)

    def test_secret_like_text_is_refused_and_file_contents_are_never_stored(self):
        self.init()
        self.write("a.txt", "CONTENT-MARKER-12345 password=hunter2")
        self.assertEqual(self.add("t1", "a.txt", description="password=hunter2")[0], 1)
        self.assertEqual(self.add("t1", "a.txt")[0], 0)
        self.launch("t1")
        text = self.rec.read_text(encoding="utf-8")
        self.assertNotIn("CONTENT-MARKER", text)
        self.assertNotIn("hunter2", text)

    def test_record_cannot_be_a_declared_file(self):
        self.root.joinpath("sub").mkdir()
        rec = self.root / "sub" / "run.json"
        self.assertEqual(cli("init", "--record", rec, "--root", self.root, "--persist")[0], 0)
        code, out = cli("add-task", "--record", rec, "--id", "t1", "--description", "d", "--file", "sub/run.json")
        self.assertEqual(code, 1)
        self.assertIn("the record itself", out["refused"])

    def _symlink(self, link, target, directory):
        try:
            os.symlink(target, link, target_is_directory=directory)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")

    def test_symlink_in_the_file_path_is_refused(self):
        self.init()
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "x.txt").write_text("secret-free")
        self._symlink(self.root / "link", outside, True)
        self.assertEqual(self.add("t1", "link/x.txt")[0], 1)
        self._symlink(self.root / "flink.txt", outside / "x.txt", False)
        self.assertEqual(self.add("t2", "flink.txt")[0], 1)

    def test_link_in_the_chain_is_refused_for_root_and_record(self):
        target_dir = self.tmp / "realdir"
        target_dir.mkdir()
        self._symlink(self.tmp / "linkdir", target_dir, True)
        code, out = cli("init", "--record", self.tmp / "linkdir" / "r.json", "--root", self.root, "--persist")
        self.assertEqual(code, 1)
        self.assertIn("link", out["refused"])
        code, out = cli("init", "--record", self.rec, "--root", self.tmp / "linkdir", "--persist")
        self.assertEqual(code, 1)
        self.assertFalse(self.rec.exists())

    def test_junction_or_link_detection_logic_with_a_stubbed_detector(self):
        self.init()
        self.write("d/a.txt")
        with mock.patch.object(runstate, "is_link", lambda p: Path(p).name == "d"):
            self.assertEqual(self.add("t1", "d/a.txt")[0], 1)
            self.assertEqual(runstate.fingerprint(self.root, "d/a.txt")["state"], "not_inspected")

    @unittest.skipUnless(os.name == "nt", "Windows junctions")
    def test_real_junction_is_refused(self):
        self.init()
        target = self.tmp / "jt"
        target.mkdir()
        (target / "x.txt").write_text("x")
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.root / "j"), str(target)],
                              capture_output=True, text=True)
        if done.returncode != 0:
            self.skipTest("could not create a junction")
        self.assertEqual(self.add("t1", "j/x.txt")[0], 1)

    def test_relative_or_missing_root_is_refused(self):
        self.assertEqual(cli("init", "--record", self.rec, "--root", "relative/dir", "--persist")[0], 1)
        self.assertEqual(cli("init", "--record", self.rec, "--root", self.tmp / "nope", "--persist")[0], 1)
        f = self.tmp / "file.txt"
        f.write_text("x")
        self.assertEqual(cli("init", "--record", self.rec, "--root", f, "--persist")[0], 1)
        self.assertFalse(self.rec.exists())


class Persistence(Base):
    def test_init_needs_an_explicit_request_and_never_overwrites(self):
        code, out = cli("init", "--record", self.rec, "--root", self.root)  # no --persist
        self.assertEqual(code, 1)
        self.assertIn("--persist", out["refused"])
        self.assertFalse(self.rec.exists())
        self.init()
        before = self.raw()
        code, out = cli("init", "--record", self.rec, "--root", self.root, "--persist")
        self.assertEqual(code, 1)
        self.assertIn("never overwritten", out["refused"])
        self.assertEqual(self.raw(), before)

    def test_init_does_not_look_at_other_records_or_handoff(self):
        (self.root / ".handoff").mkdir()
        (self.rec.parent / "older.json").write_text("{ not json")
        self.init()
        self.assertEqual(sorted(p.name for p in (self.root / ".handoff").iterdir()), [])
        self.assertEqual(self.record()["tasks"], [])

    def test_record_has_schema_version_one_and_no_extra_files_remain(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        self.assertEqual(self.record()["schema_version"], 1)
        self.assertEqual(self.listing(), ["run.json"])

    def test_failed_replace_keeps_the_previous_record_and_cleans_its_temporary(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        before = self.raw()
        with mock.patch.object(runstate.os, "replace", side_effect=OSError("disk full")):
            code, out = self.launch("t1")
        self.assertEqual(code, 2)
        self.assertEqual(self.raw(), before)
        self.assertEqual(self.listing(), ["run.json"])
        self.assertEqual(self.launch("t1")[0], 0)  # the record is still usable

    def test_failed_write_during_init_leaves_nothing_behind(self):
        with mock.patch.object(runstate.os, "replace", side_effect=OSError("disk full")):
            code, _ = cli("init", "--record", self.rec, "--root", self.root, "--persist")
        self.assertEqual(code, 2)
        self.assertEqual(self.listing(), [])

    def test_failed_temporary_creation_keeps_the_record(self):
        self.init()
        before = self.raw()
        with mock.patch.object(runstate.tempfile, "mkstemp", side_effect=OSError("no space")):
            code, _ = self.add("t1", "a.txt")
        self.assertEqual(code, 2)
        self.assertEqual(self.raw(), before)

    def test_a_record_changed_by_someone_else_during_the_command_is_refused(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        path, record, _ = runstate.load(str(self.rec))
        other = copy.deepcopy(record)
        other["revision"] += 1  # an external writer got in first
        self.put(other)
        task = runstate.find_task(record, "t1")
        runstate.move(task, "blocked", "note")
        with self.assertRaises(runstate.Refused):
            runstate.save(path, record, record["revision"])
        self.assertEqual(self.record()["revision"], other["revision"])

    def test_queries_write_nothing(self):
        self.init()
        self.write("a.txt")
        self.to_end_reported("t1", "a.txt")
        self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        self.write("a.txt", "later")
        before = (self.raw(), self.rec.stat().st_mtime_ns, self.listing(), sorted(p.name for p in self.root.iterdir()))
        boom = OSError("a query must not write")
        with mock.patch.object(runstate.tempfile, "mkstemp", side_effect=boom), \
                mock.patch.object(runstate.os, "replace", side_effect=boom), \
                mock.patch.object(runstate.os, "open", side_effect=boom):
            self.assertEqual(cli("compare", "--record", self.rec, "--id", "t1")[0], 0)
            self.assertEqual(self.status()[0], 1)
            self.assertEqual(cli("validate", "--record", self.rec)[0], 0)
        after = (self.raw(), self.rec.stat().st_mtime_ns, self.listing(), sorted(p.name for p in self.root.iterdir()))
        self.assertEqual(before, after)

    def test_work_files_are_never_modified_by_any_command(self):
        self.init()
        path = self.write("a.txt", "keep me", mtime=1_700_000_000_000_000_000)
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        self.to_end_reported("t1", "a.txt")
        self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        self.status()
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)

    def test_no_process_network_or_shell_is_used(self):
        def forbidden(*a, **k):
            raise AssertionError("the tool must not start processes or use the network")

        with mock.patch.object(subprocess, "Popen", forbidden), mock.patch.object(subprocess, "run", forbidden), \
                mock.patch.object(os, "system", forbidden), mock.patch.object(socket, "socket", forbidden), \
                mock.patch.object(socket, "create_connection", forbidden):
            self.init()
            self.write("a.txt")
            self.to_end_reported("t1", "a.txt")
            self.assertEqual(self.reconcile("t1", [self.insp("a.txt", "unchanged")])[0], 0)
            self.assertEqual(self.status()[0], 0)

    def test_source_imports_only_the_standard_library_without_process_or_network_modules(self):
        source = (REPO / "tools" / "runstate.py").read_text(encoding="utf-8")
        for word in ("subprocess", "socket", "urllib", "http", "requests", "yaml", "os.system", "os.popen",
                     "shutil", "ctypes", "multiprocessing", "threading", "signal"):
            self.assertNotIn("import " + word, source)
            self.assertNotIn("from " + word, source)
        self.assertNotIn("os.system", source)
        self.assertNotIn("os.popen", source)


class Tampering(Base):
    """Rejections must hold on edited records, not only on what the CLI accepts."""

    def build(self):
        self.init()
        self.write("a.txt", "v1")
        self.write("b.txt", "v1")
        self.to_end_reported("t1", "a.txt")
        self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        self.add("t2", "b.txt")
        self.launch("t2")
        return self.record()

    def assert_rejected(self, record, label):
        self.put(record)
        raw = self.raw()
        self.assertEqual(cli("validate", "--record", self.rec)[0], 1, label)
        self.assertEqual(self.status()[0], 1, label)
        for argv in (["add-task", "--id", "t9", "--description", "d", "--file", "z.txt"],
                     ["launch", "--id", "t2"], ["compare", "--id", "t1"]):
            code, out = cli(argv[0], "--record", self.rec, *argv[1:])
            self.assertEqual(code, 1, label)
            self.assertIn("inconsistent", out["refused"], label)
        self.assertEqual(self.raw(), raw, label + ": a rejected record must not be rewritten")

    def test_manipulated_records(self):
        base = self.build()
        cases = {}

        def case(name, edit):
            record = copy.deepcopy(base)
            edit(record)
            cases[name] = record

        case("unknown version", lambda r: r.update(schema_version=2))
        case("string version", lambda r: r.update(schema_version="1"))
        case("bool version", lambda r: r.update(schema_version=True))
        case("extra top field", lambda r: r.update(extra=1))
        case("bad revision", lambda r: r.update(revision="1"))
        case("relative root", lambda r: r.update(root="work"))
        case("state outside the set", lambda r: r["tasks"][0].update(state="done"))
        case("pending with a launch", lambda r: (r["tasks"][1].update(state="pending")))
        case("reconciled without end confirmation", lambda r: r["tasks"][0].update(end_confirmation=None))
        case("reconciled without reconciliation", lambda r: r["tasks"][0].update(reconciliations=[]))
        case("history jump", lambda r: r["tasks"][1]["history"].append(
            {"at": r["created_at"], "from": "launched", "to": "reconciled", "note": "forged"}))
        case("history/state mismatch", lambda r: r["tasks"][1].update(state="end_reported"))
        case("state without launch", lambda r: r["tasks"][1].update(launched_at=None, baseline={}))
        case("baseline for a file not declared", lambda r: r["tasks"][1]["baseline"].update(
            {"other.txt": {"state": "absent"}}))
        case("missing baseline", lambda r: r["tasks"][1].update(baseline={}))
        case("malformed fingerprint", lambda r: r["tasks"][1]["baseline"].update(
            {"b.txt": {"state": "file", "size": 1, "sha256": "zz"}}))
        case("duplicate id", lambda r: r["tasks"][1].update(id="T1"))
        case("path outside root", lambda r: r["tasks"][1].update(files=["../x.txt"]))
        case("absolute path", lambda r: r["tasks"][1].update(files=["/etc/hosts"]))
        case("sensitive path", lambda r: r["tasks"][1].update(files=[".env"]))
        case("duplicate files", lambda r: r["tasks"][1].update(files=["b.txt", "b.txt"], baseline={}))
        case("empty reference", lambda r: r["tasks"][0]["reconciliations"][0]["files"]["a.txt"].update(reference=""))
        case("contradictory declared", lambda r: r["tasks"][0]["reconciliations"][0]["files"]["a.txt"].update(
            declared="changed"))
        case("contradictory comparison", lambda r: r["tasks"][0]["reconciliations"][0]["files"]["a.txt"].update(
            comparison="modified", declared="changed"))
        case("not_inspected reconciled", lambda r: r["tasks"][0]["reconciliations"][0]["files"]["a.txt"].update(
            comparison="not_inspected"))
        case("end confirmation without method", lambda r: r["tasks"][0]["end_confirmation"].update(method=""))
        case("end confirmation on a pending task", lambda r: r["tasks"][1].update(
            end_confirmation={"method": "m", "reference": "r", "at": r["created_at"]}, launched_at=None, baseline={},
            state="pending", history=r["tasks"][1]["history"][:1]))
        case("reconciliations on a non-reconciled task", lambda r: r["tasks"][1].update(
            reconciliations=copy.deepcopy(r["tasks"][0]["reconciliations"])))
        case("naive timestamp", lambda r: r.update(created_at="2026-01-01T00:00:00"))
        for name, record in cases.items():
            with self.subTest(case=name):
                self.assert_rejected(record, name)

    JUNK = ([], {}, None, 0, 1, -1, 1.5, True, False, "", "x", [None], {"a": 1})

    @staticmethod
    def _paths(node, prefix=()):
        """Every position (containers and leaves) of a JSON value, as key paths."""
        yield prefix
        if isinstance(node, dict):
            for key, value in node.items():
                yield from Tampering._paths(value, prefix + (key,))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                yield from Tampering._paths(value, prefix + (index,))

    @staticmethod
    def _set(record, path, value):
        node = record
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    def test_reported_case_history_from_a_list_is_a_structured_rejection(self):
        self.init()
        self.write("a.txt")
        self.add("t1", "a.txt")
        self.launch("t1")
        record = self.record()
        record["tasks"][0]["history"][1]["from"] = []
        self.put(record)
        raw = self.raw()
        self.assertEqual(runstate.validate_record(record) != [], True)
        code, out = cli("validate", "--record", self.rec)  # a traceback would raise here instead of returning
        self.assertEqual(code, 1)
        self.assertFalse(out["ok"])
        self.assertIn("not a known state name", out["refused"])
        self.assertEqual(self.raw(), raw)
        # through the real command line too: no traceback, a structured JSON line on stdout, exit code 1
        done = subprocess.run([sys.executable, "-B", str(REPO / "tools" / "runstate.py"), "validate", "--record",
                               str(self.rec)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertNotIn("Traceback", done.stderr + done.stdout)
        self.assertFalse(json.loads(done.stdout)["ok"])
        self.assertEqual(self.raw(), raw)

    def test_state_fields_with_wrong_types_are_rejected_not_crashed(self):
        base = self.build()
        spots = [("tasks", 1, "history", 1, "from"), ("tasks", 1, "history", 1, "to"),
                 ("tasks", 1, "history", 0, "from"), ("tasks", 1, "history", 0, "to"),
                 ("tasks", 1, "state"), ("tasks", 0, "state")]
        for spot in spots:
            for junk in self.JUNK:
                record = copy.deepcopy(base)
                self._set(record, spot, copy.deepcopy(junk))
                if record == base:  # the junk value equals the original (e.g. null for the creation entry)
                    continue
                with self.subTest(spot=spot, junk=junk):
                    problems = runstate.validate_record(record)  # must return, never raise
                    self.assertIsInstance(problems, list)
                    self.assertTrue(problems)
                    self.put(record)
                    raw = self.raw()
                    for argv in (["validate"], ["reconciliation-status"], ["compare", "--id", "t1"]):
                        code, out = cli(argv[0], "--record", self.rec, *argv[1:])
                        self.assertEqual(code, 1)
                        self.assertFalse(out["ok"])
                    self.assertEqual(self.raw(), raw)

    def test_any_value_replaced_by_junk_never_crashes_the_validator(self):
        base = self.build()
        checked = 0
        for path in self._paths(base):
            if not path:
                continue
            for junk in self.JUNK:
                record = copy.deepcopy(base)
                self._set(record, path, copy.deepcopy(junk))
                with self.subTest(path=path, junk=junk):
                    problems = runstate.validate_record(record)
                    self.assertIsInstance(problems, list)
                    checked += 1
        self.assertGreater(checked, 1000)

    def test_valid_transitions_still_validate_after_the_type_checks(self):
        self.init()
        self.write("a.txt")
        self.to_end_reported("t1", "a.txt")
        self.reconcile("t1", [self.insp("a.txt", "unchanged")])
        self.add("t2", "a.txt")
        for to in ("blocked", "pending"):
            self.assertEqual(self.trans("t2", to)[0], 0)
        self.launch("t2")
        for to in ("unknown", "end_reported", "unknown", "blocked", "unknown"):
            self.assertEqual(self.trans("t2", to)[0], 0, to)
        self.assertEqual(runstate.validate_record(self.record()), [])
        self.assertEqual(cli("validate", "--record", self.rec)[0], 0)

    def test_unmodified_record_is_valid(self):
        self.build()
        self.assertEqual(cli("validate", "--record", self.rec)[0], 0)

    def test_corrupt_json_is_rejected_without_rewriting(self):
        self.init()
        for text in ("{ not json", "", "[]", "null", "\ufeff{}"):
            with self.subTest(text=text):
                self.rec.write_text(text, encoding="utf-8")
                before = self.raw()
                for argv in (["validate"], ["reconciliation-status"], ["add-task", "--id", "t", "--description",
                                                                      "d", "--file", "a.txt"]):
                    self.assertEqual(cli(argv[0], "--record", self.rec, *argv[1:])[0], 1)
                self.assertEqual(self.raw(), before)

    def test_truncated_record_is_rejected(self):
        self.build()
        data = self.raw()
        self.rec.write_bytes(data[: len(data) // 2])
        self.assertEqual(cli("validate", "--record", self.rec)[0], 1)

    def test_missing_record_is_a_usage_problem(self):
        self.assertEqual(cli("validate", "--record", self.rec)[0], 2)
        self.assertEqual(cli("reconciliation-status", "--record", self.rec)[0], 2)

    def test_record_that_is_a_directory_or_oversized_is_rejected(self):
        self.rec.mkdir()
        self.assertEqual(cli("validate", "--record", self.rec)[0], 1)
        self.rec.rmdir()
        self.init()
        with mock.patch.object(runstate, "MAX_RECORD_BYTES", 10):
            self.assertEqual(cli("reconciliation-status", "--record", self.rec)[0], 1)

    def test_a_consistent_forgery_is_not_detectable(self):
        """Documented limit: the tool validates internal consistency, not who wrote the record."""
        base = self.build()
        forged = copy.deepcopy(base)
        forged["tasks"][1]["end_confirmation"] = {"method": "invented", "reference": "invented",
                                                  "at": forged["created_at"]}
        self.put(forged)
        self.assertEqual(cli("validate", "--record", self.rec)[0], 0)


class Surface(Base):
    def test_help_and_usage_errors(self):
        self.assertEqual(cli("--help")[0], 0)
        self.assertEqual(cli("no-such-command")[0], 2)
        self.assertEqual(cli("launch")[0], 2)

    def test_full_example_from_the_docs(self):
        self.init()
        self.write("src/app.txt", "v1")
        self.assertEqual(self.add("api", "src/app.txt", "src/new.txt", description="fictitious api work")[0], 0)
        self.assertEqual(self.launch("api")[0], 0)
        self.write("src/app.txt", "v2")
        self.write("src/new.txt", "n")
        self.assertEqual(self.trans("api", "end_reported", "executor's final message received")[0], 0)
        self.assertEqual(self.status()[0], 1)
        self.assertEqual(self.confirm("api", "session list shows the subagent finished", "session-note-7")[0], 0)
        items = [self.insp("src/app.txt", "changed", "evidence check c3"),
                 self.insp("src/new.txt", "changed", "evidence check c4")]
        self.assertEqual(self.reconcile("api", items)[0], 0)
        code, out = self.status()
        self.assertEqual(code, 0)
        self.assertIn("not mean mission accepted", out["statement"])


PACKAGED = REPO / "skills" / "pmc" / "scripts" / "runstate.py"
WORKFLOW = REPO / "skills" / "pmc" / "references" / "workflow.md"


class PackagedJourney(Base):
    """The copy packaged inside pmc, run as an installed pmc would, over a fictitious two-task mission."""

    def run_packaged(self, *argv):
        done = subprocess.run([sys.executable, "-B", str(PACKAGED), *map(str, argv)], cwd=str(self.tmp),
                              capture_output=True, text=True)
        self.assertNotIn("Traceback", done.stderr)
        return done.returncode, json.loads(done.stdout) if done.stdout.strip().startswith("{") else done.stdout

    def test_one_task_reconciled_and_one_with_an_unconfirmed_end(self):
        self.assertEqual(PACKAGED.read_bytes(), (REPO / "tools" / "runstate.py").read_bytes())
        self.write("api/handler.txt", "v1")
        self.write("ui/page.txt", "v1")
        rec = self.rec
        self.assertEqual(self.run_packaged("init", "--record", rec, "--root", self.root, "--persist")[0], 0)
        for task_id, rel in (("api", "api/handler.txt"), ("ui", "ui/page.txt")):
            self.assertEqual(self.run_packaged("add-task", "--record", rec, "--id", task_id, "--description",
                                               "fictitious " + task_id, "--file", rel)[0], 0)
            self.assertEqual(self.run_packaged("launch", "--record", rec, "--id", task_id)[0], 0)
        # api finishes: edits its file, reports, the end is declared, the change is inspected and reconciled
        self.write("api/handler.txt", "v2")
        self.assertEqual(self.run_packaged("transition", "--record", rec, "--id", "api", "--to", "end_reported",
                                           "--note", "final report received")[0], 0)
        self.assertEqual(self.run_packaged("confirm-end", "--record", rec, "--id", "api", "--method",
                                           "client listed the subagent as finished", "--reference", "note-1")[0], 0)
        code, out = self.run_packaged("compare", "--record", rec, "--id", "api")
        self.assertEqual(out["files"]["api/handler.txt"]["comparison"], "modified")
        items = self.inspections([self.insp("api/handler.txt", "changed", "evidence check c1")])
        self.assertEqual(self.run_packaged("reconcile", "--record", rec, "--id", "api", "--inspections", items)[0], 0)
        # ui is interrupted: its end is not confirmed, and it wrote something before stopping
        self.write("ui/page.txt", "half")
        self.assertEqual(self.run_packaged("transition", "--record", rec, "--id", "ui", "--to", "unknown",
                                           "--note", "stalled; the stop came from an unknown source")[0], 0)
        code, out = self.run_packaged("reconcile", "--record", rec, "--id", "ui", "--inspections",
                                      self.inspections([self.insp("ui/page.txt", "changed")], "ui.json"))
        self.assertEqual(code, 1)
        self.assertIn("not confirmed", out["refused"])
        code, out = self.run_packaged("reconciliation-status", "--record", rec)
        self.assertEqual(code, 1)
        self.assertEqual(out["groups"]["reconciled_current"], ["api"])
        self.assertEqual(out["groups"]["end_unknown"], ["ui"])
        self.assertFalse(out["all_launched_reconciled_and_current"])
        ui = [t for t in out["tasks"] if t["id"] == "ui"][0]
        self.assertIn("NOT SAFE to reassign", ui["reassignment"])
        self.assertIn("does not mean mission accepted", out["statement"])
        # the independent part is untouched by the unknown one; a later edit of api's file makes it stale
        self.write("api/handler.txt", "v3")
        code, out = self.run_packaged("reconciliation-status", "--record", rec)
        self.assertEqual(out["groups"]["reconciled_stale"], ["api"])
        self.assertEqual(out["groups"]["end_unknown"], ["ui"])

    def test_the_workflow_only_names_commands_and_flags_that_exist(self):
        import re
        text = WORKFLOW.read_text(encoding="utf-8")
        start = text.index("**Run record (optional).**")
        section = text[start:text.index("**Reviewers.**", start)]
        parser = runstate.build_parser()
        commands = set(runstate.COMMANDS)
        named = set(re.findall(r"(?:runstate\.py |`)([a-z][a-z-]+)(?= --)", section))
        self.assertEqual(named - commands, set())
        self.assertTrue({"init", "add-task", "launch", "confirm-end", "reconcile", "compare", "transition",
                         "reconciliation-status"} <= named, named)
        for flag in re.findall(r"`?(--[a-z][a-z-]+)", section):
            known = {opt for action in parser._actions for opt in action.option_strings}
            for sub in parser._subparsers._group_actions[0].choices.values():
                known |= {opt for action in sub._actions for opt in action.option_strings}
            self.assertIn(flag, known | {"--format"}, flag)
        for phrase in ("third, separate authorization", "does not mean mission", "not safe to reassign",
                       "no reliable baseline"):
            self.assertIn(phrase, " ".join(section.split()))  # line breaks do not matter


if __name__ == "__main__":
    unittest.main()
