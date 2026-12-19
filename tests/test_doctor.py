"""Behavior tests for tools/doctor.py.

Everything runs in temporary directories with mocks for PATH lookups and tool
execution: no real tool is ever started. Real links are created when the
environment allows it (junctions on Windows; symbolic links need privileges and
are SKIPPED with the reason otherwise, never silently passed).
"""
import builtins
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import doctor  # noqa: E402

if doctor.vs is None:  # pragma: no cover - the project's dev environment has PyYAML
    raise unittest.SkipTest(f"validate_skills is not importable: {doctor.VALIDATOR_ERROR}")

SECRET = "TOPSECRETMARKER"


def norm(path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def make_skill(root: Path, name: str, extra: str = "") -> Path:
    skill = root / name
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Does {name}.\n---\nSee [ref](references/a.md).\n{extra}", encoding="utf-8"
    )
    (skill / "references" / "a.md").write_text(f"# A for {name}\n", encoding="utf-8")
    return skill


def make_collection(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name in doctor.SKILLS:
        make_skill(root, name)
    return root


def no_tools(_name):
    return None


def by_id(report):
    return {c["id"]: c for c in report["checks"]}


def make_junction(link: Path, target: Path) -> bool:
    if os.name != "nt":
        return False
    done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    return done.returncode == 0 and link.exists()


class Recorder:
    """Records paths opened, listed or read, and the modes used to open files."""

    def __init__(self):
        self.paths: list[str] = []
        self.write_opens: list[str] = []
        self._stack = ExitStack()

    def _wrap(self, original, is_open=False):
        def wrapper(*args, **kwargs):
            target = args[0] if args else kwargs.get("file", kwargs.get("path"))
            if target is not None and not isinstance(target, int):
                self.paths.append(norm(target))
                if is_open:
                    mode = args[1] if len(args) > 1 else kwargs.get("mode", "r")
                    if any(flag in str(mode) for flag in "wax+"):
                        self.write_opens.append(norm(target))
            return original(*args, **kwargs)

        return wrapper

    def __enter__(self):
        for owner, name, is_open in ((builtins, "open", True), (io, "open", True), (os, "scandir", False),
                                     (os, "listdir", False)):
            self._stack.enter_context(mock.patch.object(owner, name, self._wrap(getattr(owner, name), is_open)))
        for name in ("read_text", "read_bytes"):
            self._stack.enter_context(mock.patch.object(Path, name, self._wrap(getattr(Path, name))))
        return self

    def __exit__(self, *exc):
        self._stack.close()

    def touched(self, forbidden) -> list[str]:
        bad = []
        for seen in self.paths:
            for item in forbidden:
                item = norm(item)
                if seen == item or seen.startswith(item + os.sep):
                    bad.append(seen)
        return bad


def no_tools_search(executable, **kwargs):
    return {"found": None, "searched": 0, "omitted": [], "candidates": []}


class DoctorTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = make_collection(self.base / "source")
        self.installed = self.base / "installed"
        shutil.copytree(self.source, self.installed)

    def run_doctor(self, **kwargs):
        kwargs.setdefault("which", no_tools)
        return doctor.diagnose(self.source, self.installed, **kwargs)

    def run_main(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(doctor, "search_path", no_tools_search):
            code = doctor.main(["--source-root", str(self.source), "--installed-root", str(self.installed), *args])
        return code, out.getvalue()


class IdenticalInstallTest(DoctorTestCase):
    def test_identical_install_passes_with_exit_zero(self):
        report = self.run_doctor()
        self.assertEqual(report["result"], "pass")
        self.assertEqual(report["exit_code"], doctor.EXIT_OK)
        compares = [c for c in report["checks"] if c["name"] == "inventory.compare"]
        self.assertEqual(len(compares), len(doctor.SKILLS))
        self.assertTrue(all(c["status"] == "pass" for c in compares))
        self.assertTrue(all(c["details"]["source_files"] == 2 for c in compares))

    def test_inventory_records_real_sha256(self):
        report = self.run_doctor()
        files = by_id(report)["skill:pmc:inventory.compare"]["details"]["files"]
        expected = hashlib.sha256((self.source / "pmc" / "references" / "a.md").read_bytes()).hexdigest()
        entry = next(f for f in files if f["path"] == "references/a.md")
        self.assertEqual(entry["source_sha256"], expected)
        self.assertEqual(entry["installed_sha256"], expected)
        self.assertEqual(entry["state"], "same")


class DifferenceTest(DoctorTestCase):
    def test_absent_skill_is_invalid_and_dependent_checks_are_skipped(self):
        shutil.rmtree(self.installed / "qa-browser")
        report = self.run_doctor()
        checks = by_id(report)
        self.assertEqual(report["exit_code"], doctor.EXIT_INVALID)
        self.assertEqual(checks["skill:qa-browser:presence.installed"]["status"], "fail")
        self.assertEqual(checks["skill:qa-browser:presence.installed"]["kind"], "invalid")
        self.assertEqual(checks["skill:qa-browser:structure.installed"]["status"], "skipped")
        self.assertEqual(checks["skill:qa-browser:inventory.compare"]["status"], "skipped")
        self.assertEqual(checks["skill:pmc:inventory.compare"]["status"], "pass")

    def test_missing_extra_and_modified_files_are_listed_by_relative_path_only(self):
        (self.installed / "pmc" / "references" / "a.md").unlink()
        (self.installed / "plan-task" / "extra.md").write_text(f"extra {SECRET}\n", encoding="utf-8")
        modified = self.installed / "handoff" / "SKILL.md"
        modified.write_text(modified.read_text(encoding="utf-8") + f"\nchanged {SECRET}\n", encoding="utf-8")
        report = self.run_doctor()
        checks = by_id(report)
        self.assertEqual(report["exit_code"], doctor.EXIT_INVALID)
        self.assertEqual(checks["skill:pmc:inventory.compare"]["details"]["missing"], ["references/a.md"])
        self.assertEqual(checks["skill:plan-task:inventory.compare"]["details"]["extra"], ["extra.md"])
        self.assertEqual(checks["skill:handoff:inventory.compare"]["details"]["different"], ["SKILL.md"])
        for rendered in (doctor.render_json(report), doctor.render_text(report)):
            self.assertNotIn(SECRET, rendered)
            self.assertNotIn(str(self.base), rendered.replace(str(self.source), "").replace(str(self.installed), ""))

    def test_structural_error_in_installed_copy_hides_yaml_content(self):
        broken = self.installed / "pmc" / "SKILL.md"
        broken.write_text(f"---\nname: pmc\ndescription: a: {SECRET}\n---\nBody\n", encoding="utf-8")
        report = self.run_doctor()
        check = by_id(report)["skill:pmc:structure.installed"]
        self.assertEqual(check["status"], "fail")
        self.assertEqual(check["kind"], "invalid")
        self.assertEqual(report["exit_code"], doctor.EXIT_INVALID)
        self.assertNotIn(SECRET, doctor.render_json(report))
        self.assertNotIn(SECRET, doctor.render_text(report))


class ReadFailureTest(DoctorTestCase):
    def test_unreadable_file_is_an_explicit_error_never_a_pass(self):
        target = norm(self.installed / "pmc" / "references" / "a.md")
        real_open = builtins.open

        def failing_open(file, *args, **kwargs):
            if not isinstance(file, int) and norm(file) == target:
                raise PermissionError("denied")
            return real_open(file, *args, **kwargs)

        with mock.patch.object(builtins, "open", failing_open):
            report = self.run_doctor()
        check = by_id(report)["skill:pmc:inventory.compare"]
        self.assertEqual(check["status"], "fail")
        self.assertEqual(check["kind"], "error")
        self.assertEqual(report["exit_code"], doctor.EXIT_INCOMPLETE)
        self.assertEqual(report["result"], "incomplete")
        self.assertTrue(any("a.md" in e for e in check["details"]["installed_errors"]))

    def test_unlistable_directory_does_not_become_two_empty_equal_inventories(self):
        real_scandir = os.scandir
        blocked = {norm(self.source / "pmc"), norm(self.installed / "pmc")}

        def failing_scandir(path="."):
            if norm(path) in blocked:
                raise PermissionError("denied")
            return real_scandir(path)

        with mock.patch.object(doctor.os, "scandir", failing_scandir):
            report = self.run_doctor()
        checks = by_id(report)
        self.assertEqual((checks["skill:pmc:inspection.installed"]["status"],
                          checks["skill:pmc:inspection.installed"]["kind"]), ("fail", "error"))
        self.assertEqual(checks["skill:pmc:inventory.compare"]["status"], "skipped")
        self.assertNotEqual(checks["skill:pmc:inventory.compare"]["status"], "pass")
        self.assertEqual(report["exit_code"], doctor.EXIT_INCOMPLETE)

    def test_empty_tree_from_pre_inspection_is_never_a_pass(self):
        empty = {"files": [], "links": [], "sensitive": [], "errors": []}
        with mock.patch.object(doctor, "inspect_tree", return_value=empty):
            report = self.run_doctor()
        inspections = [c for c in report["checks"] if c["name"].startswith("inspection.")]
        self.assertTrue(all(c["status"] == "fail" and c["kind"] == "error" for c in inspections))
        compares = [c for c in report["checks"] if c["name"] == "inventory.compare"]
        self.assertTrue(all(c["status"] == "skipped" for c in compares))
        self.assertEqual(report["exit_code"], doctor.EXIT_INCOMPLETE)

    def test_empty_hash_inventories_are_never_equal(self):
        with mock.patch.object(doctor, "hash_files", return_value={"hashes": {}, "errors": []}):
            report = self.run_doctor()
        compares = [c for c in report["checks"] if c["name"] == "inventory.compare"]
        self.assertTrue(all(c["status"] == "fail" and c["kind"] == "error" for c in compares))
        self.assertEqual(report["exit_code"], doctor.EXIT_INCOMPLETE)

    def test_differences_and_errors_together_give_exit_two_and_keep_the_differences(self):
        (self.installed / "pmc" / "references" / "a.md").write_text("changed\n", encoding="utf-8")
        target = norm(self.installed / "handoff" / "references" / "a.md")
        real_open = builtins.open

        def failing_open(file, *args, **kwargs):
            if not isinstance(file, int) and norm(file) == target:
                raise PermissionError("denied")
            return real_open(file, *args, **kwargs)

        with mock.patch.object(builtins, "open", failing_open):
            report = self.run_doctor()
        self.assertEqual(report["exit_code"], doctor.EXIT_INCOMPLETE)
        self.assertEqual(by_id(report)["skill:pmc:inventory.compare"]["details"]["different"], ["references/a.md"])


class LinkAndScopeTest(DoctorTestCase):
    def setUp(self):
        super().setUp()
        self.outside = self.base / "outside"
        self.outside.mkdir()
        (self.outside / "SKILL.md").write_text(f"---\nname: pmc\ndescription: x\n---\n{SECRET}\n", encoding="utf-8")
        (self.outside / "notes.txt").write_text(SECRET, encoding="utf-8")

    def _replace_with_link(self, kind):
        shutil.rmtree(self.installed / "pmc")
        link = self.installed / "pmc"
        if kind == "junction":
            if not make_junction(link, self.outside):
                self.skipTest("could not create a junction in this environment")
            self.addCleanup(lambda: os.rmdir(link) if os.path.lexists(link) else None)
        else:
            try:
                os.symlink(self.outside, link, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"could not create a symbolic link here: {exc.__class__.__name__}: {exc}")
            self.addCleanup(lambda: os.unlink(link) if os.path.lexists(link) else None)

    def _assert_link_rejected_without_reading(self, report, recorder):
        check = by_id(report)["skill:pmc:presence.installed"]
        self.assertEqual(check["status"], "fail")
        self.assertEqual(check["kind"], "invalid")
        self.assertEqual(report["exit_code"], doctor.EXIT_INVALID)
        self.assertEqual(recorder.touched([self.outside, self.installed / "pmc"]), [])
        self.assertNotIn(SECRET, doctor.render_json(report))

    def test_junction_to_outside_is_rejected_without_reading_the_target(self):
        self._replace_with_link("junction")
        with Recorder() as rec:
            report = self.run_doctor()
        self._assert_link_rejected_without_reading(report, rec)

    def test_symlink_to_outside_is_rejected_without_reading_the_target(self):
        self._replace_with_link("symlink")
        with Recorder() as rec:
            report = self.run_doctor()
        self._assert_link_rejected_without_reading(report, rec)

    def test_link_detected_by_is_link_is_never_opened_even_without_real_links(self):
        link_path = norm(self.installed / "pmc")
        real_is_link = doctor.vs.is_link
        with mock.patch.object(doctor.vs, "is_link", lambda p: norm(p) == link_path or real_is_link(p)):
            with Recorder() as rec:
                report = self.run_doctor()
        check = by_id(report)["skill:pmc:presence.installed"]
        self.assertEqual((check["status"], check["kind"]), ("fail", "invalid"))
        self.assertEqual(rec.touched([self.installed / "pmc"]), [])

    def test_link_inside_a_skill_is_listed_and_not_read(self):
        inner = self.installed / "pmc" / "references" / "ext"
        link_path = norm(inner)
        inner.mkdir()
        (inner / "inside.md").write_text(SECRET, encoding="utf-8")
        real_is_link = doctor.vs.is_link
        with mock.patch.object(doctor.vs, "is_link", lambda p: norm(p) == link_path or real_is_link(p)):
            with Recorder() as rec:
                report = self.run_doctor()
        checks = by_id(report)
        check = checks["skill:pmc:inspection.installed"]
        self.assertEqual((check["status"], check["kind"]), ("fail", "invalid"))
        self.assertIn("references/ext", check["details"]["links"])
        self.assertEqual(checks["skill:pmc:structure.installed"]["status"], "skipped")
        self.assertEqual(checks["skill:pmc:inventory.compare"]["status"], "skipped")
        self.assertEqual([p for p in rec.touched([inner]) if p != link_path], [])
        self.assertNotIn(SECRET, doctor.render_json(report))

    def test_only_the_six_skills_are_read_not_neighbors_or_secret_files(self):
        decoy_dir = self.installed / "synced"
        decoy_dir.mkdir()
        (decoy_dir / "SKILL.md").write_text(SECRET, encoding="utf-8")
        (self.installed / ".env").write_text(SECRET, encoding="utf-8")
        (self.source / "notes-outside-skills.txt").write_text(SECRET, encoding="utf-8")
        with Recorder() as rec:
            report = self.run_doctor()
        self.assertEqual(report["exit_code"], doctor.EXIT_OK)
        self.assertEqual(rec.touched([decoy_dir, self.installed / ".env", self.source / "notes-outside-skills.txt"]), [])

    def test_sensitive_file_name_inside_a_skill_is_flagged_and_not_read(self):
        secret_file = self.installed / "pmc" / ".env"
        secret_file.write_text(SECRET, encoding="utf-8")
        with Recorder() as rec:
            report = self.run_doctor()
        check = by_id(report)["skill:pmc:inspection.installed"]
        self.assertEqual((check["status"], check["kind"]), ("fail", "invalid"))
        self.assertIn(".env", check["details"]["sensitive"])
        self.assertEqual(rec.touched([secret_file]), [])
        self.assertNotIn(SECRET, doctor.render_json(report))


class PreInspectionTest(DoctorTestCase):
    """The path pre-inspection runs first: rejected trees are never opened, listed or validated."""

    def spy_validator(self):
        return mock.patch.object(doctor.vs, "validate_skill", wraps=doctor.vs.validate_skill)

    def validated_dirs(self, spy):
        return [norm(call.args[0]) for call in spy.call_args_list]

    def run_recorded(self):
        with self.spy_validator() as spy, Recorder() as rec:
            report = self.run_doctor()
        return report, rec, spy

    def assert_rejected_not_validated(self, report, spy, side, skill, cause="inspection_rejected"):
        checks = by_id(report)
        structure = checks[f"skill:{skill}:structure.{side}"]
        self.assertEqual(structure["status"], "skipped")
        self.assertEqual(structure["details"]["skipped_because"], cause)
        self.assertIn("pre-inspection", structure["reason"])
        root = self.installed if side == "installed" else self.source
        self.assertNotIn(norm(root / skill), self.validated_dirs(spy))
        self.assertEqual(checks[f"skill:{skill}:inventory.compare"]["status"], "skipped")

    def test_secret_markdown_file_is_never_opened_or_validated(self):
        secret = self.installed / "pmc" / "secret.md"
        secret.write_text(f"# {SECRET}\n", encoding="utf-8")
        report, rec, spy = self.run_recorded()
        check = by_id(report)["skill:pmc:inspection.installed"]
        self.assertEqual((check["status"], check["kind"]), ("fail", "invalid"))
        self.assertIn("secret.md", check["details"]["sensitive"])
        self.assertEqual(rec.touched([secret]), [])
        self.assert_rejected_not_validated(report, spy, "installed", "pmc")
        self.assertEqual(report["exit_code"], doctor.EXIT_INVALID)
        self.assertNotIn(SECRET, doctor.render_json(report))
        self.assertNotIn(SECRET, doctor.render_text(report))

    def test_secret_markdown_file_in_the_source_tree_is_not_read_either(self):
        secret = self.source / "plan-task" / "references" / "secret.md"
        secret.write_text(f"# {SECRET}\n", encoding="utf-8")
        report, rec, spy = self.run_recorded()
        self.assertEqual(rec.touched([secret]), [])
        self.assert_rejected_not_validated(report, spy, "source", "plan-task")
        self.assertEqual(report["exit_code"], doctor.EXIT_INVALID)

    def test_sensitive_directory_is_neither_listed_nor_descended_into(self):
        for relative in ("credentials", "references/.ssh"):
            with self.subTest(relative=relative):
                directory = self.installed / "pmc" / relative
                directory.mkdir(parents=True)
                (directory / "notes.txt").write_text(SECRET, encoding="utf-8")
                (directory / "notes.md").write_text(SECRET, encoding="utf-8")
                report, rec, spy = self.run_recorded()
                check = by_id(report)["skill:pmc:inspection.installed"]
                self.assertEqual((check["status"], check["kind"]), ("fail", "invalid"))
                self.assertIn(relative, check["details"]["sensitive"])
                # no open, read or directory listing at or below the sensitive directory
                self.assertEqual(rec.touched([directory]), [])
                self.assert_rejected_not_validated(report, spy, "installed", "pmc")
                self.assertNotIn(SECRET, doctor.render_json(report))
                shutil.rmtree(directory)

    def test_inspect_tree_applies_the_filter_to_every_segment(self):
        skill = make_skill(self.base / "tree", "pmc")
        (skill / "a" / "b").mkdir(parents=True)
        (skill / "a" / "b" / "ok.md").write_text("ok", encoding="utf-8")
        (skill / "a" / "Credentials-old").mkdir()
        (skill / "a" / "Credentials-old" / "x.txt").write_text(SECRET, encoding="utf-8")
        (skill / "a" / "b" / "my_secret_notes.txt").write_text(SECRET, encoding="utf-8")
        with Recorder() as rec:
            tree = doctor.inspect_tree(skill)
        self.assertEqual(tree["sensitive"], ["a/Credentials-old", "a/b/my_secret_notes.txt"])
        self.assertIn("a/b/ok.md", tree["files"])
        self.assertNotIn("a/Credentials-old/x.txt", tree["files"])
        self.assertEqual(rec.touched([skill / "a" / "Credentials-old", skill / "a" / "b" / "my_secret_notes.txt"]), [])
        self.assertEqual(tree["errors"], [])

    def test_failed_pre_inspection_is_incomplete_and_distinct_from_an_invalid_install(self):
        (self.installed / "plan-task" / "secret.md").write_text(SECRET, encoding="utf-8")  # rejected: invalid
        real_scandir = os.scandir
        blocked = norm(self.installed / "pmc")

        def failing_scandir(path="."):
            if norm(path) == blocked:
                raise PermissionError("denied")
            return real_scandir(path)

        with self.spy_validator() as spy, mock.patch.object(doctor.os, "scandir", failing_scandir):
            report = self.run_doctor()
        checks = by_id(report)
        incomplete = checks["skill:pmc:inspection.installed"]
        rejected = checks["skill:plan-task:inspection.installed"]
        self.assertEqual((incomplete["status"], incomplete["kind"]), ("fail", "error"))
        self.assertEqual((rejected["status"], rejected["kind"]), ("fail", "invalid"))
        self.assert_rejected_not_validated(report, spy, "installed", "pmc", cause="inspection_incomplete")
        self.assert_rejected_not_validated(report, spy, "installed", "plan-task")
        self.assertEqual(report["result"], "incomplete")
        self.assertEqual(report["exit_code"], doctor.EXIT_INCOMPLETE)
        self.assertNotEqual(checks["skill:pmc:inventory.compare"]["status"], "pass")

    def test_one_unlistable_subdirectory_makes_the_inspection_incomplete_even_if_files_remain(self):
        real_scandir = os.scandir
        blocked = norm(self.installed / "pmc" / "references")

        def failing_scandir(path="."):
            if norm(path) == blocked:
                raise PermissionError("denied")
            return real_scandir(path)

        with self.spy_validator() as spy, mock.patch.object(doctor.os, "scandir", failing_scandir):
            report = self.run_doctor()
        check = by_id(report)["skill:pmc:inspection.installed"]
        self.assertEqual((check["status"], check["kind"]), ("fail", "error"))
        self.assertEqual(check["details"]["files"], 1)  # SKILL.md was found; the tree is still not complete
        self.assertTrue(any("references" in e for e in check["details"]["errors"]))
        self.assert_rejected_not_validated(report, spy, "installed", "pmc", cause="inspection_incomplete")
        self.assertEqual(report["exit_code"], doctor.EXIT_INCOMPLETE)

    def test_rejected_install_alone_is_exit_one_not_two(self):
        (self.installed / "pmc" / "secret.md").write_text(SECRET, encoding="utf-8")
        report, _rec, _spy = self.run_recorded()
        self.assertEqual((report["result"], report["exit_code"]), ("fail", doctor.EXIT_INVALID))

    def test_the_six_normal_skills_are_inspected_validated_and_compared(self):
        events = []
        real_inspect, real_validate = doctor.inspect_tree, doctor.vs.validate_skill

        def inspect(directory):
            events.append(("inspect", norm(directory)))
            return real_inspect(directory)

        def validate(directory):
            events.append(("validate", norm(directory)))
            return real_validate(directory)

        with mock.patch.object(doctor, "inspect_tree", inspect), mock.patch.object(doctor.vs, "validate_skill", validate):
            report = self.run_doctor()
        self.assertEqual(report["exit_code"], doctor.EXIT_OK)
        validated = [path for kind, path in events if kind == "validate"]
        expected = {norm(root / name) for root in (self.source, self.installed) for name in doctor.SKILLS}
        self.assertEqual(sorted(validated), sorted(expected))
        for index, (kind, path) in enumerate(events):
            if kind == "validate":
                self.assertIn(("inspect", path), events[:index], f"{path} was validated before its pre-inspection")
        compares = [c for c in report["checks"] if c["name"] == "inventory.compare"]
        self.assertEqual(len(compares), len(doctor.SKILLS))
        self.assertTrue(all(c["status"] == "pass" for c in compares))

    def test_a_file_that_becomes_a_link_after_inspection_is_not_opened(self):
        skill = self.installed / "pmc"
        victim = norm(skill / "references" / "a.md")
        real_is_link = doctor.vs.is_link
        with mock.patch.object(doctor.vs, "is_link", lambda p: norm(p) == victim or real_is_link(p)):
            with Recorder() as rec:
                result = doctor.hash_files(skill, ["SKILL.md", "references/a.md"])
        self.assertIn("SKILL.md", result["hashes"])
        self.assertNotIn("references/a.md", result["hashes"])
        self.assertTrue(any("references/a.md" in e for e in result["errors"]))
        self.assertEqual(rec.touched([victim]), [])


class InstalledModeTest(DoctorTestCase):
    """--installed-only checks the collection by itself and never claims integrity."""

    def diagnose_installed(self, **kwargs):
        kwargs.setdefault("which", no_tools)
        return doctor.diagnose(None, self.installed, **kwargs)

    def test_valid_collection_passes_without_any_equality_claim(self):
        report = self.diagnose_installed()
        self.assertEqual((report["result"], report["exit_code"]), ("pass", doctor.EXIT_OK))
        self.assertEqual(report["mode"], "installed")
        self.assertIs(report["integrity_verified"], False)
        self.assertIsNone(report["roots"]["source"])
        compares = [c for c in report["checks"] if c["name"] == "inventory.compare"]
        self.assertEqual(len(compares), len(doctor.SKILLS))
        self.assertTrue(all(c["status"] == "not_applicable" for c in compares))
        self.assertTrue(all("not compared" in c["reason"] for c in compares))
        for rendered in (doctor.render_json(report), doctor.render_text(report)):
            self.assertNotIn("identical", rendered)
        self.assertIn("integrity is NOT verified", doctor.render_text(report))
        structure = [c for c in report["checks"] if c["name"] == "structure.installed"]
        self.assertTrue(len(structure) == len(doctor.SKILLS) and all(c["status"] == "pass" for c in structure))

    def test_a_modified_installed_file_is_not_detectable_without_a_source_and_says_so(self):
        (self.installed / "pmc" / "references" / "a.md").write_text("changed\n", encoding="utf-8")
        report = self.diagnose_installed()
        self.assertEqual(report["exit_code"], doctor.EXIT_OK)
        self.assertIs(report["integrity_verified"], False)

    def test_missing_skill_is_an_invalid_installation(self):
        shutil.rmtree(self.installed / "handoff")
        report = self.diagnose_installed()
        checks = by_id(report)
        self.assertEqual((checks["skill:handoff:presence.installed"]["status"],
                          checks["skill:handoff:presence.installed"]["kind"]), ("fail", "invalid"))
        self.assertEqual(report["exit_code"], doctor.EXIT_INVALID)
        self.assertIs(report["integrity_verified"], False)

    def test_broken_reference_is_reported_by_the_shared_validator(self):
        skill_md = self.installed / "plan-task" / "SKILL.md"
        skill_md.write_text(skill_md.read_text(encoding="utf-8") + "\nSee [gone](references/missing.md).\n", encoding="utf-8")
        report = self.diagnose_installed()
        check = by_id(report)["skill:plan-task:structure.installed"]
        self.assertEqual((check["status"], check["kind"]), ("fail", "invalid"))
        self.assertTrue(any("missing" in e for e in check["details"]["errors"]))
        self.assertEqual(report["exit_code"], doctor.EXIT_INVALID)

    def test_source_is_never_read_in_installed_mode(self):
        out = io.StringIO()
        with Recorder() as rec, redirect_stdout(out), mock.patch.object(doctor, "search_path", no_tools_search):
            code = doctor.main(["--installed-root", str(self.installed), "--installed-only"])
        default_source = Path(doctor.__file__).resolve().parent.parent / "skills"
        self.assertEqual(code, doctor.EXIT_OK)
        self.assertEqual(rec.touched([default_source, self.source]), [])

    def test_installed_only_and_source_root_are_mutually_exclusive(self):
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                doctor.main(["--installed-root", str(self.installed), "--installed-only",
                             "--source-root", str(self.source)])
        self.assertEqual(caught.exception.code, 2)

    def test_sensitive_names_and_links_are_still_rejected_without_reading(self):
        secret = self.installed / "pmc" / "secret.md"
        secret.write_text(SECRET, encoding="utf-8")
        link = self.installed / "qa-browser" / "references" / "ext"
        link.mkdir()
        (link / "inside.md").write_text(SECRET, encoding="utf-8")
        link_path = norm(link)
        real_is_link = doctor.vs.is_link
        with mock.patch.object(doctor.vs, "is_link", lambda p: norm(p) == link_path or real_is_link(p)):
            with mock.patch.object(doctor.vs, "validate_skill", wraps=doctor.vs.validate_skill) as spy, Recorder() as rec:
                report = self.diagnose_installed()
        checks = by_id(report)
        self.assertEqual(report["exit_code"], doctor.EXIT_INVALID)
        self.assertEqual(checks["skill:pmc:structure.installed"]["details"]["skipped_because"], "inspection_rejected")
        self.assertEqual(checks["skill:qa-browser:structure.installed"]["status"], "skipped")
        validated = [norm(call.args[0]) for call in spy.call_args_list]
        self.assertNotIn(norm(self.installed / "pmc"), validated)
        self.assertNotIn(norm(self.installed / "qa-browser"), validated)
        self.assertEqual(rec.touched([secret]), [])
        self.assertEqual([p for p in rec.touched([link]) if p != link_path], [])
        self.assertNotIn(SECRET, doctor.render_json(report))

    def test_comparing_a_tree_with_itself_is_refused(self):
        sources = [self.installed, self.installed / "."]
        try:
            sources.append(Path(os.path.relpath(self.installed)))
        except ValueError:  # Windows: the temporary folder is on another drive, so no relative path exists
            pass
        for source in sources:
            with self.subTest(source=str(source)):
                report = doctor.diagnose(source, self.installed, which=no_tools)
                check = by_id(report)["roots:root.source"]
                self.assertEqual((check["status"], check["kind"]), ("fail", "error"))
                self.assertIn("same directory", check["reason"])
                self.assertEqual(report["exit_code"], doctor.EXIT_INCOMPLETE)
                self.assertIs(report["integrity_verified"], False)
                self.assertFalse(any(c["name"] == "inventory.compare" and c["status"] == "pass" for c in report["checks"]))

    def test_compare_mode_still_verifies_integrity_only_on_a_real_match(self):
        report = self.run_doctor()
        self.assertEqual(report["mode"], "compare")
        self.assertIs(report["integrity_verified"], True)
        (self.installed / "pmc" / "references" / "a.md").write_text("changed\n", encoding="utf-8")
        self.assertIs(self.run_doctor()["integrity_verified"], False)


class PackagedRunTest(unittest.TestCase):
    """Run the copy packaged inside pmc, as an installed pmc would, from another directory."""

    REPO = Path(__file__).resolve().parent.parent

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.collection = make_collection(self.base / "skills")
        self.scripts = self.collection / "pmc" / "scripts"
        shutil.copytree(self.REPO / "skills" / "pmc" / "scripts", self.scripts)
        self.packaged_names = sorted(os.listdir(self.scripts))
        self.elsewhere = self.base / "some-other-project"
        self.elsewhere.mkdir()

    def run_script(self, *args, cwd=None):
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONSTARTUP")}
        return subprocess.run([sys.executable, "-B", str(self.scripts / "doctor.py"), *args], cwd=cwd or self.elsewhere,
                              capture_output=True, text=True, timeout=60, env=env)

    def test_runs_from_another_directory_without_the_checkout(self):
        (self.elsewhere / "validate_skills.py").write_text("raise SystemExit('the working directory must not be used')\n")
        (self.elsewhere / "yaml.py").write_text("raise ImportError('the working directory must not be used')\n")
        done = self.run_script("--installed-root", str(self.collection), "--installed-only", "--format", "json")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        report = json.loads(done.stdout)
        self.assertEqual((report["mode"], report["result"]), ("installed", "pass"))
        self.assertIs(report["integrity_verified"], False)
        self.assertEqual(report["roots"]["installed"], str(self.collection))
        self.assertEqual(done.stderr, "")
        self.assertEqual(sorted(os.listdir(self.scripts)), self.packaged_names)  # -B: no __pycache__ appeared

    def test_missing_pyyaml_is_reported_as_incomplete_without_installing_anything(self):
        (self.scripts / "yaml.py").write_text("raise ImportError('blocked for this test')\n", encoding="utf-8")
        done = self.run_script("--installed-root", str(self.collection), "--installed-only", "--format", "json")
        self.assertEqual(done.returncode, doctor.EXIT_INCOMPLETE, done.stderr)
        report = json.loads(done.stdout)
        self.assertEqual(report["result"], "incomplete")
        check = by_id(report)["environment:validator"]
        self.assertEqual((check["status"], check["kind"]), ("fail", "error"))
        self.assertIn("PyYAML", check["reason"])
        self.assertIn("never installs", check["reason"])
        self.assertFalse(any(c["name"] == "structure.installed" and c["status"] == "pass" for c in report["checks"]))
        self.assertIs(report["integrity_verified"], False)

    def test_missing_validator_next_to_the_doctor_is_incomplete(self):
        (self.scripts / "validate_skills.py").unlink()
        done = self.run_script("--installed-root", str(self.collection), "--installed-only", "--format", "json")
        self.assertEqual(done.returncode, doctor.EXIT_INCOMPLETE)
        self.assertEqual(json.loads(done.stdout)["result"], "incomplete")

    def test_compare_mode_without_a_source_explains_what_to_do(self):
        done = self.run_script("--installed-root", str(self.collection), "--format", "json")
        self.assertEqual(done.returncode, doctor.EXIT_INCOMPLETE)
        report = json.loads(done.stdout)
        reason = by_id(report)["roots:root.source"]["reason"]
        self.assertIn("--installed-only", reason)
        self.assertIs(report["integrity_verified"], False)

    def test_skill_missing_in_the_installed_collection_is_exit_one(self):
        shutil.rmtree(self.collection / "qa-browser")
        done = self.run_script("--installed-root", str(self.collection), "--installed-only")
        self.assertEqual(done.returncode, doctor.EXIT_INVALID, done.stdout)
        self.assertIn("qa-browser", done.stdout)

    def test_compare_mode_with_explicit_sources_works_from_the_packaged_copy(self):
        source = make_collection(self.base / "sources")
        shutil.copytree(self.scripts, source / "pmc" / "scripts")
        done = self.run_script("--installed-root", str(self.collection), "--source-root", str(source), "--format", "json")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        report = json.loads(done.stdout)
        self.assertEqual(report["mode"], "compare")
        self.assertIs(report["integrity_verified"], True)


class RootAndValidatorTest(DoctorTestCase):
    def test_missing_installed_root_is_incomplete_and_still_valid_json(self):
        shutil.rmtree(self.installed)
        code, output = self.run_main("--format", "json")
        report = json.loads(output)
        self.assertEqual(code, doctor.EXIT_INCOMPLETE)
        self.assertEqual(report["result"], "incomplete")
        self.assertEqual(by_id(report)["roots:root.installed"]["kind"], "error")

    def test_unavailable_validator_cannot_produce_a_pass(self):
        with mock.patch.object(doctor, "vs", None), mock.patch.object(doctor, "VALIDATOR_ERROR", "ImportError: yaml"):
            report = self.run_doctor()
        self.assertEqual(report["exit_code"], doctor.EXIT_INCOMPLETE)
        self.assertEqual(by_id(report)["environment:validator"]["status"], "fail")
        reason = by_id(report)["environment:validator"]["reason"]
        self.assertIn("PyYAML", reason)
        self.assertIn("never installs", reason)
        self.assertFalse(any(c["name"] == "inventory.compare" and c["status"] == "pass" for c in report["checks"]))


class OutputAndExitCodeTest(DoctorTestCase):
    def test_json_is_valid_stable_and_the_only_thing_on_stdout(self):
        code1, out1 = self.run_main("--format", "json")
        code2, out2 = self.run_main("--format", "json")
        self.assertEqual((code1, code2), (0, 0))
        self.assertEqual(out1, out2)
        report = json.loads(out1)
        self.assertEqual(report["schema_version"], doctor.SCHEMA_VERSION)
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["skills"], list(doctor.SKILLS))
        self.assertEqual(set(report["roots"]), {"source", "installed"})
        self.assertEqual(report["summary"]["total"], len(report["checks"]))
        self.assertNotIn("\x1b", out1)
        ids = [c["id"] for c in report["checks"]]
        self.assertEqual(len(ids), len(set(ids)))
        skill_order = [c["skill"] for c in report["checks"] if c["skill"]]
        collapsed = [s for i, s in enumerate(skill_order) if i == 0 or s != skill_order[i - 1]]
        self.assertEqual(collapsed, list(doctor.SKILLS))
        for check in report["checks"]:
            self.assertIn(check["status"], ("pass", "fail", "skipped", "not_applicable"))
            self.assertTrue(check["reason"])

    def test_text_output_has_no_color_codes_and_states_the_scope(self):
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertNotIn("\x1b", out)
        self.assertIn("does not measure model quality", out)

    def test_invalid_arguments_exit_two(self):
        for argv in ([], ["--installed-root"], ["--installed-root", str(self.installed), "--format", "xml"],
                     ["--installed-root", str(self.installed), "--bogus"]):
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    doctor.main(argv)
                self.assertEqual(caught.exception.code, 2)

    def test_exit_code_reflects_difference(self):
        (self.installed / "pmc" / "references" / "a.md").write_text("changed\n", encoding="utf-8")
        code, out = self.run_main("--format", "json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["result"], "fail")

    def test_run_writes_nothing(self):
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for root in (self.source, self.installed)
                  for p in root.rglob("*") if p.is_file()}
        names_before = sorted(p.name for p in self.base.rglob("*"))
        with Recorder() as rec:
            self.run_doctor()
        self.assertEqual(rec.write_opens, [])
        after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for root in (self.source, self.installed)
                 for p in root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(names_before, sorted(p.name for p in self.base.rglob("*")))


class ToolsTest(DoctorTestCase):
    def fake_which(self, mapping):
        return lambda name: mapping.get(name)

    def test_absent_tools_are_skipped_and_do_not_invalidate_the_skills(self):
        report = self.run_doctor()
        checks = by_id(report)
        self.assertEqual(report["exit_code"], doctor.EXIT_OK)
        self.assertEqual(checks["tool:agent-browser:detect"]["status"], "skipped")
        self.assertIn("QA", checks["tool:agent-browser:detect"]["reason"])
        self.assertIn("planning, review", checks["tool:agent-browser:detect"]["reason"])
        self.assertFalse(checks["tool:agent-browser:detect"]["required"])

    def test_no_tool_is_executed_unless_probing_is_requested(self):
        runner = mock.Mock()
        which = self.fake_which({"git": "C:/tools/git.exe", "agent-browser": "C:/tools/ab.exe"})
        report = self.run_doctor(which=which, runner=runner, windows=True)
        runner.assert_not_called()
        probed = self.run_doctor(which=which, runner=mock.Mock(return_value=subprocess.CompletedProcess([], 0, b"v", b"")),
                                 probe_tools=True, windows=True)
        self.assertEqual(by_id(probed)["tool:git:version"]["status"], "pass")
        self.assertEqual(by_id(report)["tool:git:detect"]["status"], "pass")
        self.assertEqual(by_id(report)["tool:git:version"]["status"], "skipped")

    def test_probe_runs_only_version_without_a_shell(self):
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, stdout=b"agent-browser 0.41.2\n", stderr=b""))
        which = self.fake_which({"git": "C:/tools/git.exe", "agent-browser": "C:/tools/ab.exe"})
        report = self.run_doctor(which=which, runner=runner, probe_tools=True, windows=True)
        self.assertEqual(runner.call_count, 2)
        for call in runner.call_args_list:
            argv = call.args[0]
            self.assertEqual(argv[1:], ["--version"])
            self.assertIs(call.kwargs["shell"], False)
            self.assertEqual(call.kwargs["timeout"], doctor.PROBE_TIMEOUT_SECONDS)
        version = by_id(report)["tool:agent-browser:version"]
        self.assertEqual(version["status"], "pass")
        self.assertEqual(version["details"]["reported_version"], "agent-browser 0.41.2")
        self.assertIn("not proof of compatibility", version["reason"])

    def test_probe_of_missing_tool_is_skipped(self):
        runner = mock.Mock()
        report = self.run_doctor(runner=runner, probe_tools=True)
        runner.assert_not_called()
        self.assertEqual(by_id(report)["tool:git:version"]["status"], "skipped")

    def test_timeout_and_failures_are_reported_but_do_not_change_the_exit_code(self):
        which = self.fake_which({"git": "C:/tools/git.exe", "agent-browser": "C:/tools/ab.exe"})
        cases = {
            "timeout": subprocess.TimeoutExpired(cmd="x", timeout=5),
            "oserror": OSError("boom"),
            "exit": subprocess.CompletedProcess([], 3, stdout=b"", stderr=b"bad"),
        }
        for label, outcome in cases.items():
            with self.subTest(label):
                runner = mock.Mock(side_effect=outcome) if isinstance(outcome, Exception) else mock.Mock(return_value=outcome)
                report = self.run_doctor(which=which, runner=runner, probe_tools=True, windows=True)
                version = by_id(report)["tool:git:version"]
                self.assertEqual(version["status"], "fail")
                self.assertFalse(version["required"])
                self.assertEqual(report["exit_code"], doctor.EXIT_OK)

    def test_cmd_wrapper_is_run_directly_only_when_its_path_is_safe(self):
        safe, reason = doctor._runnable(r"C:\Users\x\AppData\Roaming\npm\agent-browser.cmd", windows=True)
        self.assertEqual(safe, [r"C:\Users\x\AppData\Roaming\npm\agent-browser.cmd", "--version"])
        self.assertIsNone(reason)
        for bad in (r"C:\a&b\tool.cmd", r"C:\a%PATH%\tool.cmd", r"C:\a^b\tool.cmd", 'C:\\a"b\\tool.cmd'):
            with self.subTest(bad=bad):
                argv, why = doctor._runnable(bad, windows=True)
                self.assertIsNone(argv)
                self.assertIn("not run", why)

    def test_wrapper_classification_with_windows_semantics_does_not_depend_on_the_host(self):
        # Literal Windows strings on purpose: _runnable only classifies text (windows=True) and opens nothing, so this
        # holds on any host. The next test exercises the whole probe with paths that suit the host.
        for path in (r"C:\npm\agent-browser.ps1", r"C:\npm\agent-browser"):
            with self.subTest(path=path):
                argv, why = doctor._runnable(path, windows=True)
                self.assertIsNone(argv)
                self.assertIn("without a shell", why)

    def test_wrappers_that_cannot_be_run_safely_are_skipped_with_a_reason(self):
        # Fixture paths are absolute for THIS host and are not in the working directory, so the working-directory guard
        # (tested separately) does not apply and the wrapper rule is what decides.
        folder = self.base / "npm"
        self.assertNotEqual(os.path.normcase(os.path.abspath(folder)), os.path.normcase(os.getcwd()),
                            "fixture error: the wrapper folder must not be the working directory")
        for name in ("agent-browser.ps1", "agent-browser"):
            path = str(folder / name)
            with self.subTest(path=name):
                runner = mock.Mock()
                detect = doctor.make_check("detect", "pass", "found", scope="tool:agent-browser", required=False,
                                           details={"found": True, "path": path})
                check = doctor.probe_tool("agent-browser", detect, runner, windows=True)
                self.assertEqual(check["status"], "skipped")
                self.assertIn("without a shell", check["reason"])
                self.assertNotIn("working directory", check["reason"])
                runner.assert_not_called()


# ----------------------------------------------------------------------------
# Tool lookup: real selection and execution with fictitious tools (no real tool, no personal installation)
# ----------------------------------------------------------------------------

WINDOWS = sys.platform == "win32"


def write_fake_tool(directory: Path, name: str, output: str, marker: Path | None = None, extension: str | None = None) -> Path:
    """A fictitious tool that prints ``output`` and, if asked, creates ``marker`` (proof that it really ran)."""
    directory.mkdir(parents=True, exist_ok=True)
    if WINDOWS:
        path = directory / (name + (extension or ".cmd"))
        lines = ["@echo off"] + ([f'echo ran> "{marker}"'] if marker else []) + [f"echo {output}"]
        path.write_bytes(("\r\n".join(lines) + "\r\n").encode("ascii"))
    else:
        path = directory / name
        lines = ["#!/bin/sh"] + ([f'echo ran > "{marker}"'] if marker else []) + [f"echo '{output}'"]
        path.write_bytes(("\n".join(lines) + "\n").encode("ascii"))
        path.chmod(0o755)
    return path


class RealToolSelectionTest(DoctorTestCase):
    """The doctor must choose a tool from an absolute PATH entry only, never from the working directory, and must run
    nothing unless ``--probe-tools`` was asked. Selection and execution are real here; only the tools are fictitious."""

    def setUp(self):
        super().setUp()
        self.project = self.base / "project"          # the working directory, with decoys planted in it
        self.bin1, self.bin2 = self.base / "bin1", self.base / "bin2"
        self.project.mkdir()
        self.decoy_marker = self.base / "decoy-ran.txt"
        self.good_marker = self.base / "good-ran.txt"
        self.original_cwd = os.getcwd()
        self.addCleanup(os.chdir, self.original_cwd)   # runs before the temporary folder is removed
        os.chdir(self.project)

    def plant_decoys(self):
        for name in ("git", "agent-browser"):
            write_fake_tool(self.project, name, f"DECOY {name} 6.6.6", self.decoy_marker)

    def environment(self, path_entries, pathext=None):
        env = {"PATH": os.pathsep.join(str(e) for e in path_entries)}
        if pathext is not None:
            env["PATHEXT"] = pathext
        return mock.patch.dict(os.environ, env)

    def doctor_report(self, **kwargs):
        return by_id(doctor.diagnose(self.source, self.installed, **kwargs))

    # --- the reproduction of the defect (what the old lookup did) -------------------------------------------------------
    @unittest.skipUnless(WINDOWS, "shutil.which adds the current directory only on Windows")
    def test_control_shutil_which_would_have_chosen_the_decoy_on_windows(self):
        if os.environ.get("NoDefaultCurrentDirectoryInExePath"):
            self.skipTest("this host already excludes the current directory from Windows executable search")
        self.plant_decoys()
        with self.environment([self.bin2]):          # PATH has only an absolute entry that does not hold the tool
            chosen = shutil.which("git")
        self.assertIsNotNone(chosen)
        self.assertEqual(os.path.normcase(os.path.abspath(chosen)), os.path.normcase(str(self.project / "git.cmd")))

    # --- the behavior of the doctor ---------------------------------------------------------------------------------
    def test_a_valid_tool_in_an_absolute_path_entry_is_found_and_probed_for_real(self):
        write_fake_tool(self.bin1, "git", "fake git 1.2.3", self.good_marker)
        write_fake_tool(self.bin1, "agent-browser", "fake agent-browser 4.5.6")
        self.plant_decoys()
        with self.environment([self.bin1]):
            checks = self.doctor_report(probe_tools=True)
        self.assertEqual(os.path.normcase(checks["tool:git:detect"]["details"]["path"]),
                         os.path.normcase(str(next(self.bin1.glob("git*")))))
        self.assertEqual(checks["tool:git:version"]["status"], "pass")
        self.assertIn("fake git 1.2.3", checks["tool:git:version"]["details"]["reported_version"])
        self.assertIn("fake agent-browser 4.5.6", checks["tool:agent-browser:version"]["details"]["reported_version"])
        self.assertTrue(self.good_marker.exists(), "the valid tool really ran")
        self.assertFalse(self.decoy_marker.exists(), "the decoy in the working directory never ran")

    def test_a_decoy_in_the_working_directory_is_not_chosen_when_the_tool_is_absent_from_path(self):
        self.plant_decoys()
        with self.environment([self.bin2]):          # an absolute entry that exists but holds no tool
            self.bin2.mkdir()
            checks = self.doctor_report(probe_tools=True)
        for label in ("git", "agent-browser"):
            detect = checks[f"tool:{label}:detect"]
            self.assertEqual((detect["status"], detect["details"]["found"], detect["details"]["path"]), ("skipped", False, None))
            self.assertIn("never searched", detect["reason"])
            self.assertIn("omitted", detect["reason"])
            reasons = {o["reason"] for o in detect["details"]["omitted"]}
            self.assertEqual(reasons, {"current-directory-not-searched"})   # reported precisely, not used
            self.assertEqual(checks[f"tool:{label}:version"]["status"], "skipped")
            self.assertIn("nothing to probe", checks[f"tool:{label}:version"]["reason"])
        self.assertFalse(self.decoy_marker.exists())

    def test_empty_and_relative_path_entries_are_skipped_and_the_absolute_order_is_kept(self):
        # relative entries that WOULD reach decoys through the working directory
        write_fake_tool(self.project / "relbin", "git", "DECOY relative", self.decoy_marker)
        write_fake_tool(self.project / "relbin", "agent-browser", "DECOY relative", self.decoy_marker)
        write_fake_tool(self.bin1, "git", "fake git FIRST")
        write_fake_tool(self.bin2, "git", "fake git SECOND")
        write_fake_tool(self.bin2, "agent-browser", "fake agent-browser SECOND")
        entries = ["", ".", "relbin", "." + os.sep + "relbin", self.bin1, "", self.bin2]
        with self.environment(entries):
            checks = self.doctor_report(probe_tools=True)
        self.assertIn("FIRST", checks["tool:git:version"]["details"]["reported_version"])        # first admitted entry wins
        self.assertIn("SECOND", checks["tool:agent-browser:version"]["details"]["reported_version"])
        omitted = checks["tool:git:detect"]["details"]["omitted"]
        self.assertEqual([(o["reason"], o["entry"]) for o in omitted if o["reason"] in ("empty", "relative")],
                         [("empty", ""), ("relative", "."), ("relative", "relbin"),
                          ("relative", "." + os.sep + "relbin")])                                   # the entries before the hit
        self.assertIn("omitted", checks["tool:git:detect"]["reason"])
        self.assertFalse(self.decoy_marker.exists())

    def test_only_relative_or_empty_entries_find_nothing(self):
        write_fake_tool(self.project / "relbin", "git", "DECOY relative", self.decoy_marker)
        self.plant_decoys()
        with self.environment(["", "relbin", "."]):
            checks = self.doctor_report(probe_tools=True)
        self.assertEqual(checks["tool:git:detect"]["details"]["found"], False)
        self.assertEqual(checks["tool:git:version"]["status"], "skipped")
        self.assertFalse(self.decoy_marker.exists())

    def test_an_absolute_entry_that_is_the_working_directory_is_skipped_and_reported(self):
        self.plant_decoys()
        write_fake_tool(self.bin1, "git", "fake git GOOD")
        with self.environment([self.project, self.bin1]):
            checks = self.doctor_report(probe_tools=True)
        detect = checks["tool:git:detect"]
        self.assertIn("GOOD", checks["tool:git:version"]["details"]["reported_version"])
        working = [o for o in detect["details"]["omitted"] if o["reason"] == "working-directory"]
        self.assertEqual(len(working), 1)
        self.assertTrue(working[0]["candidate"].lower().startswith("git"))      # what was there, and left alone
        self.assertFalse(self.decoy_marker.exists())

    def test_a_missing_tool_is_not_an_error_and_names_what_was_searched(self):
        with self.environment([self.bin1]):
            self.bin1.mkdir()
            report = doctor.diagnose(self.source, self.installed)
        checks = by_id(report)
        self.assertEqual(report["exit_code"], doctor.EXIT_OK)
        self.assertEqual(checks["tool:git:detect"]["details"]["absolute_entries_searched"], 1)
        self.assertIn("not found on PATH", checks["tool:git:detect"]["reason"])

    def test_nothing_is_executed_without_probe_tools(self):
        write_fake_tool(self.bin1, "git", "fake git 1.2.3", self.good_marker)
        write_fake_tool(self.bin1, "agent-browser", "fake agent-browser", self.good_marker)
        self.plant_decoys()
        with self.environment([self.bin1]):
            checks = self.doctor_report()
        self.assertEqual(checks["tool:git:detect"]["status"], "pass")
        self.assertEqual(checks["tool:git:version"]["status"], "skipped")
        self.assertIn("not requested", checks["tool:git:version"]["reason"])
        self.assertFalse(self.good_marker.exists())
        self.assertFalse(self.decoy_marker.exists())

    def test_the_probe_keeps_its_restrictions(self):
        tool = write_fake_tool(self.bin1, "git", "fake git 1.2.3")
        runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, b"fake git 1.2.3\n", b""))
        with self.environment([self.bin1]):
            checks = self.doctor_report(probe_tools=True, runner=runner)
        self.assertEqual(checks["tool:git:version"]["status"], "pass")
        (argv,), kwargs = runner.call_args_list[0]
        self.assertEqual((os.path.normcase(argv[0]), argv[1:]), (os.path.normcase(str(tool)), ["--version"]))
        self.assertIs(kwargs["shell"], False)
        self.assertEqual(kwargs["timeout"], doctor.PROBE_TIMEOUT_SECONDS)
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)

    def test_a_path_in_the_working_directory_is_never_probed_even_if_a_lookup_returned_it(self):
        decoy = write_fake_tool(self.project, "git", "DECOY", self.decoy_marker)
        runner = mock.Mock()
        detect = doctor.make_check("detect", "pass", "found", scope="tool:git", required=False,
                                   details={"found": True, "path": str(decoy)})
        check = doctor.probe_tool("git", detect, runner)
        self.assertEqual(check["status"], "skipped")
        self.assertIn("working directory", check["reason"])
        runner.assert_not_called()
        self.assertFalse(self.decoy_marker.exists())

    def test_the_working_directory_guard_applies_before_wrapper_classification_with_windows_semantics(self):
        # a wrapper that WOULD be refused for being a wrapper is refused for being in the working directory first
        for extension in (".ps1", None, ".exe"):          # on POSIX the fixture is simply an executable file
            decoy = write_fake_tool(self.project, "agent-browser", "DECOY", self.decoy_marker, extension=extension)
            with self.subTest(extension=extension):
                runner = mock.Mock()
                detect = doctor.make_check("detect", "pass", "found", scope="tool:agent-browser", required=False,
                                           details={"found": True, "path": str(decoy)})
                check = doctor.probe_tool("agent-browser", detect, runner, windows=True)
                self.assertEqual(check["status"], "skipped")
                self.assertIn("working directory", check["reason"])
                self.assertNotIn("without a shell", check["reason"])
                runner.assert_not_called()
        self.assertFalse(self.decoy_marker.exists())

    @unittest.skipUnless(WINDOWS, "PATHEXT applies to Windows")
    def test_pathext_order_is_honored_among_admitted_entries(self):
        write_fake_tool(self.bin1, "git", "fake git FROM-BAT", extension=".bat")
        write_fake_tool(self.bin1, "git", "fake git FROM-CMD", extension=".cmd")
        for pathext, expected in ((".BAT;.CMD", "git.bat"), (".CMD;.BAT", "git.cmd")):
            with self.subTest(pathext=pathext), self.environment([self.bin1], pathext=pathext):
                found = doctor.search_path("git")["found"]
                self.assertEqual(os.path.basename(found).lower(), expected)
        with self.environment([self.bin1], pathext=".EXE;;bad;.\\x;.CMD"):         # unusable PATHEXT items are ignored
            self.assertEqual(os.path.basename(doctor.search_path("git")["found"]).lower(), "git.cmd")


class PathEntryRulesTest(unittest.TestCase):
    """Pure rules, independent of the host: what counts as an absolute PATH entry."""

    def test_windows_entries(self):
        for entry in (r"C:\bin", "C:/bin", r"c:\Program Files\Git\cmd", r"\\server\share\bin"):
            with self.subTest(entry=entry):
                self.assertTrue(doctor._is_absolute_entry(entry, True))
        for entry in ("", ".", "bin", r".\bin", r"..\bin", r"\bin", "C:bin", "C:", "bin;x"):
            with self.subTest(entry=entry):
                self.assertFalse(doctor._is_absolute_entry(entry, True))

    def test_posix_entries(self):
        for entry in ("/usr/bin", "/"):
            self.assertTrue(doctor._is_absolute_entry(entry, False), entry)
        for entry in ("", ".", "bin", "./bin", "../bin", "~/bin"):
            self.assertFalse(doctor._is_absolute_entry(entry, False), entry)

    def test_relative_candidate_names_are_refused(self):
        for name in ("", ".", "..", "sub/git", "..\\git", "C:git"):
            with self.subTest(name=name):
                result = doctor.search_path(name, path_env=os.pathsep.join([os.path.abspath(os.sep)]), windows=True)
                self.assertIsNone(result["found"])
                self.assertEqual(result["omitted"][0]["reason"], "relative-candidate")

    def test_the_summary_names_what_was_omitted_and_why(self):
        text = doctor._omitted_summary([{"entry": "", "reason": "empty"}, {"entry": ".", "reason": "relative"},
                                        {"entry": "bin", "reason": "relative"}])
        self.assertEqual(text, "; omitted: 1 empty PATH entry, 2 relative PATH entries")
        self.assertEqual(doctor._omitted_summary([]), "")


if __name__ == "__main__":
    unittest.main()
