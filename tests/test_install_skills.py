"""Behavior tests for tools/install_skills.py.

Everything happens in temporary directories with fictitious installations and backups. The personal
installation is never touched. Real directory links (symlinks, and junctions on Windows) are used where the
environment can create them; a kind that cannot be created is reported as a skipped subtest, never as run.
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

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import install_skills as inst  # noqa: E402

if inst.vs is None or inst.sync is None:  # pragma: no cover - the project's dev environment has PyYAML
    raise unittest.SkipTest("validate_skills is not importable")

SECRET = "TOPSECRETMARKER"
SIX = inst.SKILLS


def norm(path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_skill(root: Path, name: str, body: str = "Body", extras: dict | None = None) -> Path:
    skill = root / name
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Does {name}.\n---\n{body}\nSee [r](references/a.md).\n",
                                    encoding="utf-8")
    (skill / "references" / "a.md").write_text(f"# A for {name}\n", encoding="utf-8")
    for rel, text in (extras or {}).items():
        path = skill / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return skill


def make_collection(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name in SIX:
        make_skill(root, name)
    return root


def make_dir_link(link: Path, target: Path, kind: str):
    if kind == "symlink":
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            return f"{exc.__class__.__name__}: {exc}"
        return None
    if os.name != "nt":
        return "junctions exist only on Windows"
    done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    return None if done.returncode == 0 and link.exists() else "mklink /J failed"


def remove_dir_link(link: Path) -> None:
    try:
        os.unlink(link)
    except OSError:
        os.rmdir(link)


class Recorder:
    """Records the paths that are opened, listed or read."""

    def __init__(self):
        self.paths: list[str] = []
        self._stack = ExitStack()

    def _wrap(self, original):
        def wrapper(*args, **kwargs):
            target = args[0] if args else kwargs.get("file", kwargs.get("path"))
            if target is not None and not isinstance(target, int):
                self.paths.append(norm(target))
            return original(*args, **kwargs)

        return wrapper

    def __enter__(self):
        for owner, name in ((builtins, "open"), (io, "open"), (os, "scandir"), (os, "listdir")):
            self._stack.enter_context(mock.patch.object(owner, name, self._wrap(getattr(owner, name))))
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


class InstallerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(os.path.realpath(self.tmp.name))
        self.source = make_collection(self.base / "source skills")  # a space on purpose
        self.target = self.base / "My Skills"                       # a space on purpose
        self.target.mkdir()
        self.synced = self.target / "synced"                        # somebody else's skill
        make_skill(self.target, "synced", body="Not ours")

    # ---- helpers ------------------------------------------------------------------------------------------
    def go(self, *args, source=None):
        out = io.StringIO()
        with redirect_stdout(out):
            code = inst.main(["--target", str(self.target), "--source-root", str(source or self.source),
                              "--format", "json", *args])
        return code, json.loads(out.getvalue())

    def go_text(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = inst.main(["--target", str(self.target), "--source-root", str(self.source), *args])
        return code, out.getvalue()

    def snapshot(self, root=None, skip_meta=False):
        root = root or self.target
        result = {}
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root).as_posix()
            if skip_meta and rel.split("/")[0] == inst.META_DIR:
                continue
            result[rel] = sha(path) if path.is_file() else "<dir>"
        return result

    def manifest(self):
        return json.loads((self.target / inst.META_DIR / inst.MANIFEST_NAME).read_text(encoding="utf-8"))

    def install(self):
        code, report = self.go("--apply")
        self.assertEqual(code, 0, report)
        self.last_backup = (report.get("applied") or {}).get("backup_id")
        return report

    def edit_source(self, skill, rel, text):
        (self.source / skill / rel).write_text(text, encoding="utf-8")

    def backup_ids(self):
        folder = self.target / inst.META_DIR / inst.BACKUPS_DIR
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def total_files(self):
        return sum(len(list((self.source / name).rglob("*.*"))) for name in SIX)

    def flag_as_links(self, *paths):
        targets = {norm(p) for p in paths}
        real = inst.vs.is_link
        return mock.patch.object(inst.vs, "is_link", lambda p: norm(p) in targets or real(p))


class PreviewAndInstallTest(InstallerCase):
    def test_preview_is_the_default_and_writes_nothing(self):
        before = self.snapshot()
        code, report = self.go()
        self.assertEqual((code, report["result"], report["mode"]), (0, "ok", "preview"))
        self.assertEqual(report["summary"]["new"], self.total_files())
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.target / inst.META_DIR).exists())

    def test_first_install_then_a_second_apply_changes_nothing(self):
        report = self.install()
        self.assertEqual(report["summary"]["new"], self.total_files())
        for name in SIX:
            for path in (self.source / name).rglob("*.*"):
                self.assertEqual(sha(self.target / name / path.relative_to(self.source / name)), sha(path))
        manifest = self.manifest()
        self.assertEqual(manifest["format_version"], inst.FORMAT_VERSION)
        self.assertEqual(len(manifest["files"]), self.total_files())
        self.assertTrue(all(len(v) == 64 for v in manifest["files"].values()))
        self.assertEqual(len(self.backup_ids()), 1)
        before = self.snapshot()
        code, again = self.go("--apply")
        self.assertEqual(code, 0, again)
        self.assertEqual(again["summary"]["identical"], self.total_files())
        self.assertIsNone(again["applied"]["backup_id"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.backup_ids()), 1)

    def test_no_temporary_files_are_left_behind(self):
        self.install()
        self.assertEqual([k for k in self.snapshot() if k.endswith(".tmp") or ".tmp" in k.rsplit("/", 1)[-1]], [])

    def test_the_text_output_names_every_state(self):
        os.makedirs(self.target / "pmc")
        shutil.copyfile(self.source / "pmc" / "SKILL.md", self.target / "pmc" / "SKILL.md")  # adoptable
        (self.target / "pmc" / "notes.txt").write_text("mine", encoding="utf-8")            # foreign
        code, text = self.go_text()
        self.assertEqual(code, 0)
        for word in ("new", "adopt", "foreign", "never adopted", "Result: OK (exit 0)", "nothing is written"):
            self.assertIn(word, text)


class UpgradeFromAnEarlierInstallTest(InstallerCase):
    """An installation made before runstate.py was packaged is upgraded in place, in a temporary target."""

    def make_earlier_release(self) -> Path:
        earlier = self.base / "earlier release" / "skills"
        shutil.copytree(REPO / "skills", earlier)
        (earlier / "pmc" / "scripts" / "runstate.py").unlink()                    # packaged later
        workflow = earlier / "pmc" / "references" / "workflow.md"
        marker = b"<!-- earlier text -->"
        workflow.write_bytes(workflow.read_bytes() + marker)  # an older, different text
        return earlier

    def doctor_exit(self) -> int:
        script = self.target / "pmc" / "scripts" / "doctor.py"
        done = subprocess.run([sys.executable, "-B", str(script), "--installed-root", str(self.target),
                               "--installed-only"], capture_output=True, text=True, cwd=str(self.base))
        return done.returncode

    def test_runstate_is_added_and_the_rest_is_updated_without_conflicts(self):
        earlier = self.make_earlier_release()
        code, report = self.go("--apply", source=earlier)
        self.assertEqual(code, 0, report)
        self.assertFalse((self.target / "pmc" / "scripts" / "runstate.py").exists())
        self.assertEqual(self.doctor_exit(), 0, "an installation without runstate.py is still valid")
        foreign = self.snapshot(self.synced)
        code, report = self.go("--apply", source=REPO / "skills")
        self.assertEqual(code, 0, report)
        self.assertEqual(report["summary"]["conflict"], 0)
        self.assertEqual(report["summary"]["new"], 1)          # runstate.py
        self.assertEqual(report["summary"]["update"], 1)       # the older workflow text
        self.assertEqual(sha(self.target / "pmc" / "scripts" / "runstate.py"), sha(REPO / "tools" / "runstate.py"))
        self.assertEqual(sha(self.target / "pmc" / "references" / "workflow.md"),
                         sha(REPO / "skills" / "pmc" / "references" / "workflow.md"))
        self.assertIn("pmc/scripts/runstate.py", self.manifest()["files"])
        self.assertEqual(self.snapshot(self.synced), foreign)   # somebody else's skill is untouched
        self.assertEqual(self.doctor_exit(), 0)
        before = self.snapshot()
        code, again = self.go("--apply", source=REPO / "skills")
        self.assertEqual((code, again["summary"]["identical"] > 0), (0, True))
        self.assertEqual(self.snapshot(), before)


class OwnershipTest(InstallerCase):
    def test_identical_preexisting_files_are_adopted_and_declared(self):
        shutil.copytree(self.source / "pmc", self.target / "pmc")
        stamp = {p: p.stat().st_mtime_ns for p in (self.target / "pmc").rglob("*") if p.is_file()}
        code, preview = self.go()
        self.assertEqual((code, preview["summary"]["adopt"]), (0, 2))
        self.install()
        self.assertEqual({p: p.stat().st_mtime_ns for p in (self.target / "pmc").rglob("*") if p.is_file()}, stamp)
        self.assertIn("pmc/SKILL.md", self.manifest()["files"])
        record = json.loads((self.target / inst.META_DIR / inst.BACKUPS_DIR / self.backup_ids()[0] /
                             inst.RECORD_NAME).read_text(encoding="utf-8"))
        self.assertEqual(sorted(op["action"] for op in record["ops"] if op["path"].startswith("pmc/")),
                         ["adopt", "adopt"])

    def test_a_managed_unchanged_file_is_updated_after_a_backup(self):
        self.install()
        old = (self.target / "pmc" / "SKILL.md").read_bytes()
        self.edit_source("pmc", "SKILL.md",
                         "---\nname: pmc\ndescription: Does pmc.\n---\nNEW BODY\nSee [r](references/a.md).\n")
        (self.source / "pmc" / "references" / "new.md").write_text("# new\n", encoding="utf-8")
        code, report = self.go("--apply")
        self.assertEqual(code, 0, report)
        self.assertEqual((report["summary"]["update"], report["summary"]["new"]), (1, 1))
        self.assertIn("NEW BODY", (self.target / "pmc" / "SKILL.md").read_text(encoding="utf-8"))
        newest = report["applied"]["backup_id"]
        backup = self.target / inst.META_DIR / inst.BACKUPS_DIR / newest / "files" / "pmc" / "SKILL.md"
        self.assertEqual(backup.read_bytes(), old)
        self.assertEqual(self.manifest()["files"]["pmc/SKILL.md"], sha(self.source / "pmc" / "SKILL.md"))

    def test_a_personal_edit_is_a_conflict_that_blocks_every_skill_and_is_preserved(self):
        self.install()
        installed = self.target / "pmc" / "SKILL.md"
        installed.write_text(f"my own change {SECRET}", encoding="utf-8")
        self.edit_source("handoff", "SKILL.md",
                         "---\nname: handoff\ndescription: Does handoff.\n---\nNEWER\nSee [r](references/a.md).\n")
        before = self.snapshot()
        code, report = self.go("--apply")
        self.assertEqual((code, report["result"]), (1, "conflict"))
        self.assertTrue(any("pmc/SKILL.md" in c for c in report["conflicts"]))
        self.assertEqual(self.snapshot(), before)  # not even handoff, whose update was fine
        self.assertEqual(installed.read_text(encoding="utf-8"), f"my own change {SECRET}")
        self.assertNotIn(SECRET, json.dumps(report))

    def test_a_personal_edit_conflicts_even_when_the_source_did_not_change(self):
        self.install()
        (self.target / "plan-task" / "references" / "a.md").write_text("edited", encoding="utf-8")
        code, report = self.go()
        self.assertEqual((code, report["summary"]["conflict"]), (1, 1))

    def test_a_different_file_with_no_record_is_a_conflict(self):
        os.makedirs(self.target / "pmc")
        (self.target / "pmc" / "SKILL.md").write_text("somebody's own pmc", encoding="utf-8")
        before = self.snapshot()
        code, report = self.go("--apply")
        self.assertEqual((code, report["result"]), (1, "conflict"))
        self.assertIn("no install record", " ".join(report["conflicts"]))
        self.assertEqual(self.snapshot(), before)

    def test_foreign_files_are_kept_listed_and_never_adopted(self):
        notes = self.target / "pmc" / "notes.txt"
        os.makedirs(notes.parent)
        notes.write_text("mine", encoding="utf-8")          # present while the installer really writes
        code, report = self.go("--apply")
        self.assertEqual(code, 0, report)
        self.assertIn("notes.txt", [f["path"] for f in report["skills"]["pmc"]["foreign"]])
        self.assertEqual(notes.read_text(encoding="utf-8"), "mine")
        self.assertNotIn("pmc/notes.txt", self.manifest()["files"])

    def test_a_sensitive_looking_foreign_file_is_listed_and_never_read(self):
        secret_file = self.target / "pmc" / "my-secret-notes.txt"
        os.makedirs(secret_file.parent)
        secret_file.write_text(SECRET, encoding="utf-8")
        with Recorder() as rec:
            code, report = self.go("--apply")
        self.assertEqual(code, 0, report)
        self.assertEqual(rec.touched([secret_file]), [])
        kinds = {f["path"]: f["kind"] for f in report["skills"]["pmc"]["foreign"]}
        self.assertIn("not read", kinds["my-secret-notes.txt"])
        self.assertEqual(secret_file.read_text(encoding="utf-8"), SECRET)

    def test_files_the_source_no_longer_has_are_reported_as_pending_and_not_deleted(self):
        (self.source / "pmc" / "references" / "extra.md").write_text("# extra\n", encoding="utf-8")
        self.install()
        (self.source / "pmc" / "references" / "extra.md").unlink()
        code, report = self.go("--apply")
        self.assertEqual(code, 0, report)
        self.assertEqual(report["skills"]["pmc"]["retired"], ["references/extra.md"])
        self.assertTrue((self.target / "pmc" / "references" / "extra.md").exists())
        self.assertEqual(report["summary"]["retired"], 1)

    def test_a_deleted_managed_file_is_recreated_as_new(self):
        self.install()
        (self.target / "qa-browser" / "references" / "a.md").unlink()
        code, report = self.go("--apply")
        self.assertEqual((code, report["summary"]["new"]), (0, 1))
        self.assertTrue((self.target / "qa-browser" / "references" / "a.md").exists())


class BlockingInputTest(InstallerCase):
    def assert_nothing_written(self, before, code, report, expected_code, expected_result):
        self.assertEqual((code, report["result"]), (expected_code, expected_result), report)
        self.assertEqual(self.snapshot(), before)

    def test_an_invalid_source_blocks_everything(self):
        (self.source / "handoff" / "SKILL.md").write_text("no frontmatter at all", encoding="utf-8")
        before = self.snapshot()
        code, report = self.go("--apply")
        self.assert_nothing_written(before, code, report, 1, "invalid")
        self.assertTrue(any("handoff" in m for m in report["invalid"]))
        self.assertEqual(report["skills"].get("handoff"), None)

    def test_a_source_with_a_sensitive_name_a_link_or_a_missing_skill_is_invalid(self):
        (self.source / "pmc" / "secret.md").write_text(SECRET, encoding="utf-8")
        shutil.rmtree(self.source / "plan-task")
        before = self.snapshot()
        with Recorder() as rec:
            code, report = self.go("--apply")
        self.assert_nothing_written(before, code, report, 1, "invalid")
        self.assertEqual(rec.touched([self.source / "pmc" / "secret.md"]), [])
        joined = " ".join(report["invalid"])
        self.assertIn("pmc", joined)
        self.assertIn("plan-task", joined)

    def test_an_incomplete_inspection_blocks_everything_with_exit_two(self):
        self.install()
        before = self.snapshot()
        real = os.scandir
        blocked = norm(self.target / "pmc")

        def failing(path="."):
            if norm(path) == blocked:
                raise PermissionError("denied")
            return real(path)

        self.edit_source("handoff", "SKILL.md",
                         "---\nname: handoff\ndescription: Does handoff.\n---\nNEWER\nSee [r](references/a.md).\n")
        with mock.patch.object(inst.doctor.os, "scandir", failing):
            code, report = self.go("--apply")
        self.assert_nothing_written(before, code, report, 2, "inspection_incomplete")
        self.assertTrue(report["inspection"])

    def test_a_target_that_does_not_exist_is_refused_and_not_created(self):
        missing = self.base / "no such folder"
        out = io.StringIO()
        with redirect_stdout(out):
            code = inst.main(["--target", str(missing), "--source-root", str(self.source), "--format", "json",
                              "--apply"])
        self.assertEqual(code, 1)
        self.assertFalse(missing.exists())

    def test_no_force_flag_exists_and_apply_is_never_implied(self):
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                inst.main(["--target", str(self.target), "--force"])
        self.assertEqual(caught.exception.code, 2)
        self.go()
        self.assertFalse((self.target / "pmc").exists())

    def test_packaging_mismatch_blocks_and_a_matching_checkout_passes(self):
        repo = self.base / "repo"
        (repo / "tools").mkdir(parents=True)
        for name in ("doctor.py", "evidence.py", "runstate.py", "validate_skills.py", "workspace_probe.py", "sync_pmc_scripts.py"):
            shutil.copyfile(REPO / "tools" / name, repo / "tools" / name)
        skills = make_collection(repo / "skills")
        scripts = skills / "pmc" / "scripts"
        scripts.mkdir()
        for name in ("doctor.py", "evidence.py", "runstate.py", "validate_skills.py", "workspace_probe.py"):
            shutil.copyfile(repo / "tools" / name, scripts / name)
        code, report = self.go(source=skills)
        self.assertEqual((code, report["packaging"]["status"]), (0, "ok"), report)
        (scripts / "doctor.py").write_text("# drifted copy\n", encoding="utf-8")
        before = self.snapshot()
        code, report = self.go("--apply", source=skills)
        self.assert_nothing_written(before, code, report, 1, "invalid")
        self.assertEqual(report["packaging"]["status"], "mismatch")
        self.assertIn("sync_pmc_scripts", " ".join(report["invalid"]))

    def test_the_real_checkout_previews_cleanly_with_its_packaging_checked(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = inst.main(["--target", str(self.target), "--source-root", str(REPO / "skills"), "--format", "json"])
        report = json.loads(out.getvalue())
        self.assertEqual((code, report["packaging"]["status"]), (0, "ok"), report)
        self.assertEqual(sorted(report["skills"]), sorted(SIX))
        self.assertEqual(report["summary"]["new"], sum(len(e["files"]) for e in report["skills"].values()))


class LinkTest(InstallerCase):
    KINDS = ("symlink", "junction")

    def test_a_skill_folder_that_is_a_real_link_is_refused_without_following_it(self):
        external = self.base / "external"
        external.mkdir()
        (external / "SKILL.md").write_text(SECRET, encoding="utf-8")
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                link = self.target / "pmc"
                reason = make_dir_link(link, external, kind)
                if reason:
                    self.skipTest(f"{kind} could not be created here: {reason}")
                try:
                    before = self.snapshot(skip_meta=True)
                    with Recorder() as rec:
                        code, report = self.go("--apply")
                    self.assertEqual((code, report["result"]), (1, "invalid"), report)
                    self.assertEqual(rec.touched([external]), [])
                    self.assertEqual(sorted(p.name for p in external.iterdir()), ["SKILL.md"])
                    self.assertFalse((self.target / inst.META_DIR).exists())
                finally:
                    remove_dir_link(link)

    def test_a_foreign_link_inside_a_skill_is_listed_and_not_followed(self):
        external = self.base / "external"
        external.mkdir()
        (external / "inside.txt").write_text(SECRET, encoding="utf-8")
        os.makedirs(self.target / "pmc")
        for kind in self.KINDS:
            with self.subTest(kind=kind):
                link = self.target / "pmc" / f"outside-{kind}"
                reason = make_dir_link(link, external, kind)
                if reason:
                    self.skipTest(f"{kind} could not be created here: {reason}")
                try:
                    with Recorder() as rec:
                        code, report = self.go()
                    self.assertEqual(code, 0, report)
                    self.assertEqual(rec.touched([external]), [])
                    self.assertIn(f"outside-{kind}", [f["path"] for f in report["skills"]["pmc"]["foreign"]])
                finally:
                    remove_dir_link(link)

    def test_links_in_the_destination_path_are_refused_by_mock(self):
        self.install()
        for flagged in (self.target / "pmc", self.target / "pmc" / "references", self.target / "pmc" / "SKILL.md"):
            with self.subTest(flagged=str(flagged.relative_to(self.target))), self.flag_as_links(flagged):
                self.edit_source("pmc", "SKILL.md",
                                 "---\nname: pmc\ndescription: Does pmc.\n---\nCHANGED\nSee [r](references/a.md).\n")
                before = self.snapshot()
                code, report = self.go("--apply")
                self.assertEqual((code, report["result"]), (1, "invalid"), report)
                self.assertEqual(self.snapshot(), before)

    def test_a_target_under_a_linked_ancestor_is_refused(self):
        with self.flag_as_links(self.base):
            code, report = self.go("--apply")
        self.assertEqual((code, report["result"]), (1, "invalid"))
        self.assertIn("symbolic link or junction", " ".join(report["invalid"]))

    def test_a_destination_that_is_not_an_ordinary_file_is_refused(self):
        os.makedirs(self.target / "pmc" / "SKILL.md")  # a directory where a file belongs
        code, report = self.go("--apply")
        self.assertEqual((code, report["result"]), (1, "invalid"))
        self.assertIn("not an ordinary file", " ".join(report["invalid"]))

    def test_a_linked_metadata_folder_is_refused(self):
        self.install()
        with self.flag_as_links(self.target / inst.META_DIR):
            code, report = self.go("--apply")
        self.assertEqual((code, report["result"]), (1, "invalid"))


class ManifestTamperingTest(InstallerCase):
    def write_manifest(self, content):
        meta = self.target / inst.META_DIR
        meta.mkdir(exist_ok=True)
        (meta / inst.MANIFEST_NAME).write_text(content if isinstance(content, str) else json.dumps(content),
                                               encoding="utf-8")

    def test_a_manifest_cannot_authorize_paths_outside_the_six_skills(self):
        good = "a" * 64
        bad_keys = ["../evil.txt", "pmc/../../evil.txt", "/etc/passwd", "C:/Windows/x", "synced/SKILL.md",
                    "pmc\\evil.txt", "pmc/.env", "pmc//x", "pmc", "other-skill/x.md", "pmc/./x"]
        outside = self.base / "evil.txt"
        for key in bad_keys:
            with self.subTest(key=key):
                self.write_manifest({"format_version": 1, "files": {key: good}})
                before = self.snapshot()
                code, report = self.go("--apply")
                self.assertEqual((code, report["result"]), (1, "invalid"), (key, report))
                self.assertIn("manifest", " ".join(report["invalid"]))
                self.assertEqual(self.snapshot(), before)
                self.assertFalse(outside.exists())
                self.assertEqual(report["skills"], {})  # nothing was compared against an untrusted manifest

    def test_malformed_manifests_are_invalid_and_block_writing(self):
        cases = {"not json": "{oops", "list": "[]", "wrong version": {"format_version": 9, "files": {}},
                 "no files": {"format_version": 1}, "bad hash": {"format_version": 1, "files": {"pmc/SKILL.md": "xyz"}}}
        for label, content in cases.items():
            with self.subTest(label):
                self.write_manifest(content)
                before = self.snapshot()
                code, report = self.go("--apply")
                self.assertEqual((code, report["result"]), (1, "invalid"), (label, report))
                self.assertEqual(self.snapshot(), before)

    def test_a_manifest_that_is_a_link_is_refused(self):
        self.install()
        with self.flag_as_links(self.target / inst.META_DIR / inst.MANIFEST_NAME):
            code, report = self.go("--apply")
        self.assertEqual((code, report["result"]), (1, "invalid"))

    def test_nothing_from_the_manifest_is_executed_or_any_process_started(self):
        self.write_manifest({"format_version": 1, "files": {"pmc/SKILL.md": "a" * 64}, "command": "echo hacked > pwned.txt",
                             "run": ["python", "-c", "open('pwned.txt','w')"]})
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no process may start")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no process may start")):
            code, _ = self.go()
        self.assertEqual(code, 0)  # the stray record only names a file that is absent: it is simply "new"
        self.assertFalse(Path("pwned.txt").exists())
        self.assertFalse((self.target / "pwned.txt").exists())

    def test_a_clean_install_starts_no_process_at_all(self):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("no process may start")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no process may start")):
            self.install()


class SafetyAndScopeTest(InstallerCase):
    def test_other_skills_are_never_listed_read_or_changed(self):
        before = self.snapshot(self.synced)
        with Recorder() as rec:
            self.install()
            self.go("--apply")
            self.go("--list-backups")
        self.assertEqual(rec.touched([self.synced]), [])
        self.assertEqual(self.snapshot(self.synced), before)

    def test_outputs_never_contain_file_contents(self):
        self.install()
        (self.target / "pmc" / "SKILL.md").write_text(f"personal {SECRET}", encoding="utf-8")
        (self.target / "pmc" / "notes.txt").write_text(f"foreign {SECRET}", encoding="utf-8")
        code, report = self.go("--apply")
        code_text, text = self.go_text("--apply")
        self.assertEqual(code, 1)
        self.assertNotIn(SECRET, json.dumps(report))
        self.assertNotIn(SECRET, text)

    def test_missing_dependency_stops_with_exit_two_and_writes_nothing(self):
        before = self.snapshot()
        with mock.patch.object(inst, "vs", None):
            code, report = self.go("--apply")
        self.assertEqual(code, 2)
        self.assertIn("never installs", report["error"])
        self.assertEqual(self.snapshot(), before)

    def test_it_runs_from_another_directory_with_spaces_in_every_path(self):
        elsewhere = self.base / "some other project"
        elsewhere.mkdir()
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONSTARTUP")}
        base_cmd = [sys.executable, "-B", str(REPO / "tools" / "install_skills.py"), "--target", str(self.target),
                    "--source-root", str(self.source), "--format", "json"]
        preview = subprocess.run(base_cmd, cwd=elsewhere, capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(preview.returncode, 0, preview.stdout + preview.stderr)
        self.assertEqual(json.loads(preview.stdout)["mode"], "preview")
        self.assertFalse((self.target / "pmc").exists())
        applied = subprocess.run(base_cmd + ["--apply"], cwd=elsewhere, capture_output=True, text=True, env=env,
                                 timeout=120)
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        self.assertTrue((self.target / "pmc" / "SKILL.md").exists())
        self.assertEqual(os.listdir(elsewhere), [])
        again = subprocess.run(base_cmd, cwd=elsewhere, capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(json.loads(again.stdout)["summary"]["identical"], self.total_files())

    def test_backups_are_never_reused_or_overwritten(self):
        self.install()
        first = self.backup_ids()[0]
        first_record = sha(self.target / inst.META_DIR / inst.BACKUPS_DIR / first / inst.RECORD_NAME)
        self.edit_source("pmc", "SKILL.md",
                         "---\nname: pmc\ndescription: Does pmc.\n---\nV2\nSee [r](references/a.md).\n")
        self.install()
        self.assertEqual(len(self.backup_ids()), 2)
        self.assertEqual(sha(self.target / inst.META_DIR / inst.BACKUPS_DIR / first / inst.RECORD_NAME), first_record)

    def test_a_colliding_backup_name_is_retried_not_reused(self):
        real = os.mkdir
        attempts = []

        def colliding(path, *args, **kwargs):
            if Path(path).parent.name == inst.BACKUPS_DIR:
                attempts.append(path)
                if len(attempts) <= 2:
                    raise FileExistsError(path)
            return real(path, *args, **kwargs)

        with mock.patch.object(inst.os, "mkdir", colliding):
            self.install()
        self.assertEqual((len(attempts), len(self.backup_ids())), (3, 1))

    def test_a_really_existing_backup_folder_is_never_reused_or_modified(self):
        real_dt = inst.dt

        class FixedDatetime(real_dt.datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = real_dt.datetime(2026, 1, 1, 12, 0, 0, tzinfo=real_dt.timezone.utc)
                return fixed if tz is not None else fixed.astimezone().replace(tzinfo=None)

        frozen = mock.Mock(datetime=FixedDatetime, timezone=real_dt.timezone)
        with mock.patch.object(inst, "dt", frozen), mock.patch.object(inst.secrets, "token_hex", return_value="abcd"):
            self.install()
            self.assertEqual(self.backup_ids(), ["20260101T120000Z-abcd"])
            record = self.target / inst.META_DIR / inst.BACKUPS_DIR / "20260101T120000Z-abcd" / inst.RECORD_NAME
            first = sha(record)
            self.edit_source("pmc", "SKILL.md",
                             "---\nname: pmc\ndescription: Does pmc.\n---\nV2\nSee [r](references/a.md).\n")
            before = self.snapshot()
            code, report = self.go("--apply")
        self.assertEqual(code, 2, report)
        self.assertEqual(sha(record), first)
        self.assertEqual(self.snapshot(), before)  # nothing was changed: the backup could not be made

    def test_list_backups_is_read_only(self):
        code, text = self.go_text("--list-backups")
        self.assertEqual((code, text), (0, "no backups\n"))
        self.install()
        before = self.snapshot()
        code, report = self.go("--list-backups")
        self.assertEqual((code, [b["status"] for b in report["backups"]]), (0, ["complete"]))
        self.assertEqual(self.snapshot(), before)


class FailureAndRecoveryTest(InstallerCase):
    def prepare_update(self):
        self.install()
        self.v1 = self.snapshot(skip_meta=True)
        self.v1_manifest = sha(self.target / inst.META_DIR / inst.MANIFEST_NAME)
        for skill in ("handoff", "pmc"):
            self.edit_source(skill, "SKILL.md",
                             f"---\nname: {skill}\ndescription: Does {skill}.\n---\nV2 {skill}\nSee [r](references/a.md).\n")
        (self.source / "pmc" / "references" / "new.md").write_text("# new\n", encoding="utf-8")

    def fail_on_replace(self, number):
        real = os.replace
        calls = []

        def flaky(src, dst, *args, **kwargs):
            calls.append(dst)
            if len(calls) == number:
                raise OSError("simulated write failure")
            return real(src, dst, *args, **kwargs)

        return mock.patch.object(inst.os, "replace", flaky)

    def test_a_failed_write_reports_what_was_applied_and_what_is_pending_and_keeps_the_backup(self):
        self.prepare_update()
        foreign = self.target / "pmc" / "mine.txt"
        foreign.write_text("keep me", encoding="utf-8")
        with self.fail_on_replace(2):
            code, report = self.go("--apply")
        self.assertEqual((code, report["result"]), (2, "failed"), report)
        applied = report["applied"]
        self.assertEqual(applied["applied"], ["handoff/SKILL.md"])
        self.assertEqual(sorted(applied["pending"]), ["pmc/SKILL.md", "pmc/references/new.md"])
        self.assertEqual(applied["manifest"], "not written")
        self.assertIn("simulated write failure", applied["error"])
        self.assertIn(applied["backup_id"], self.backup_ids())
        self.assertIn("V2 handoff", (self.target / "handoff" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertNotIn("V2 pmc", (self.target / "pmc" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(foreign.read_text(encoding="utf-8"), "keep me")
        self.assertEqual(sha(self.target / inst.META_DIR / inst.MANIFEST_NAME), self.v1_manifest)
        record = json.loads((self.target / inst.META_DIR / inst.BACKUPS_DIR / applied["backup_id"] /
                             inst.RECORD_NAME).read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "failed")

    def test_recovery_after_a_partial_failure_restores_the_previous_state(self):
        self.prepare_update()
        with self.fail_on_replace(2):
            _, report = self.go("--apply")
        backup_id = report["applied"]["backup_id"]
        before = self.snapshot()
        code, preview = self.go("--recover", backup_id)
        self.assertEqual((code, preview["result"], preview["applied"]), (0, "ok", False), preview)
        self.assertIn({"path": "handoff/SKILL.md", "do": "restore"}, preview["actions"])
        self.assertEqual(self.snapshot(), before)  # the recovery preview writes nothing
        code, done = self.go("--recover", backup_id, "--apply")
        self.assertEqual(code, 0, done)
        self.assertEqual(done["done"]["restored"], ["handoff/SKILL.md"])
        self.assertEqual(self.snapshot(skip_meta=True), self.v1)
        self.assertEqual(sha(self.target / inst.META_DIR / inst.MANIFEST_NAME), self.v1_manifest)

    def test_recovery_after_a_successful_update_restores_files_removes_created_ones_and_the_manifest(self):
        self.prepare_update()
        self.install()
        newest = self.last_backup
        self.assertTrue((self.target / "pmc" / "references" / "new.md").exists())
        code, done = self.go("--recover", newest, "--apply")
        self.assertEqual(code, 0, done)
        self.assertEqual(self.snapshot(skip_meta=True), self.v1)
        self.assertEqual(sha(self.target / inst.META_DIR / inst.MANIFEST_NAME), self.v1_manifest)
        again = self.go("--recover", newest, "--apply")  # safe to repeat
        self.assertEqual(again[0], 0)
        self.assertEqual(again[1]["done"]["restored"] + again[1]["done"]["removed"], [])

    def test_recovering_the_very_first_install_removes_only_what_it_created(self):
        pre = self.snapshot()
        mine = self.target / "pmc" / "mine.txt"
        os.makedirs(mine.parent)
        mine.write_text("mine", encoding="utf-8")
        self.install()
        code, done = self.go("--recover", self.backup_ids()[0], "--apply")
        self.assertEqual(code, 0, done)
        self.assertEqual(mine.read_text(encoding="utf-8"), "mine")
        self.assertFalse((self.target / "pmc" / "SKILL.md").exists())
        self.assertFalse((self.target / inst.META_DIR / inst.MANIFEST_NAME).exists())
        self.assertFalse((self.target / "handoff").exists())
        self.assertTrue(set(pre) <= set(self.snapshot()))

    def test_recovery_is_refused_when_a_file_changed_after_the_install(self):
        self.prepare_update()
        self.install()
        newest = self.last_backup
        edited = self.target / "pmc" / "SKILL.md"
        edited.write_text(f"edited after the install {SECRET}", encoding="utf-8")
        before = self.snapshot()
        code, report = self.go("--recover", newest, "--apply")
        self.assertEqual((code, report["result"]), (1, "conflict"), report)
        self.assertTrue(any("pmc/SKILL.md" in c for c in report["conflicts"]))
        self.assertEqual(self.snapshot(), before)  # nothing restored, nothing removed
        self.assertEqual(edited.read_text(encoding="utf-8"), f"edited after the install {SECRET}")
        self.assertNotIn(SECRET, json.dumps(report))

    def test_a_file_created_by_the_install_and_edited_afterwards_is_not_removed_by_recovery(self):
        self.install()
        created = self.target / "pmc" / "references" / "a.md"
        created.write_text(f"mine {SECRET}", encoding="utf-8")
        before = self.snapshot()
        code, report = self.go("--recover", self.last_backup, "--apply")
        self.assertEqual((code, report["result"]), (1, "conflict"), report)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(created.read_text(encoding="utf-8"), f"mine {SECRET}")

    def test_a_changed_manifest_alone_is_a_recovery_conflict(self):
        self.install()
        manifest_path = self.target / inst.META_DIR / inst.MANIFEST_NAME
        data = self.manifest()
        data["files"]["pmc/extra-note.md"] = "b" * 64        # a later change to the manifest only
        manifest_path.write_text(json.dumps(data), encoding="utf-8")
        before = self.snapshot()
        code, report = self.go("--recover", self.last_backup, "--apply")
        self.assertEqual((code, report["result"]), (1, "conflict"), report)
        self.assertIn("manifest", " ".join(report["conflicts"]))
        self.assertEqual(self.snapshot(), before)

    def test_recovery_of_an_older_install_is_a_conflict_when_a_later_one_changed_the_manifest(self):
        self.install()
        first = self.backup_ids()[0]
        self.edit_source("pmc", "SKILL.md", "---\nname: pmc\ndescription: Does pmc.\n---\nV2\nSee [r](references/a.md).\n")
        self.install()
        before = self.snapshot()
        code, report = self.go("--recover", first, "--apply")
        self.assertEqual(code, 1, report)
        self.assertEqual(self.snapshot(), before)

    def test_a_manifest_write_failure_is_reported_and_recoverable(self):
        pre = self.snapshot()
        real = inst.sync._write_replacing

        def failing(dest, data):
            if Path(dest).name == inst.MANIFEST_NAME:
                raise OSError("manifest failure")
            return real(dest, data)

        with mock.patch.object(inst.sync, "_write_replacing", failing):
            code, report = self.go("--apply")
        self.assertEqual((code, report["result"]), (2, "failed"))
        self.assertEqual(len(report["applied"]["applied"]), self.total_files())
        self.assertEqual(report["applied"]["manifest"], "not written")
        code, done = self.go("--recover", report["applied"]["backup_id"], "--apply")
        self.assertEqual(code, 0, done)
        self.assertEqual(self.snapshot(skip_meta=True), {k: v for k, v in pre.items()})

    def test_a_tampered_backup_record_cannot_authorize_paths_and_a_damaged_backup_is_incomplete(self):
        self.prepare_update()
        self.install()
        newest = self.last_backup
        folder = self.target / inst.META_DIR / inst.BACKUPS_DIR / newest
        original = (folder / inst.RECORD_NAME).read_text(encoding="utf-8")
        record = json.loads(original)
        for bad in ("../outside.txt", "synced/SKILL.md", "/abs/path", "pmc/../../x"):
            with self.subTest(path=bad):
                tampered = json.loads(original)
                tampered["ops"][0]["path"] = bad
                (folder / inst.RECORD_NAME).write_text(json.dumps(tampered), encoding="utf-8")
                before = self.snapshot()
                code, report = self.go("--recover", newest, "--apply")
                self.assertEqual((code, report["result"]), (1, "invalid"), report)
                self.assertEqual(self.snapshot(), before)
        (folder / inst.RECORD_NAME).write_text(original, encoding="utf-8")
        update_op = next(op for op in record["ops"] if op["action"] == "update")
        (folder / "files" / Path(*update_op["path"].split("/"))).write_bytes(b"damaged")
        before = self.snapshot()
        code, report = self.go("--recover", newest, "--apply")
        self.assertEqual((code, report["result"]), (2, "inspection_incomplete"), report)
        self.assertEqual(self.snapshot(), before)

    def test_unknown_or_malformed_ids_are_rejected(self):
        for bad in ("nope", "../x", "20260101T000000Z-zzzz", "20260101T000000Z-abcd"):
            with self.subTest(id=bad):
                code, report = self.go("--recover", bad, "--apply")
                self.assertEqual((code, report["result"]), (1, "invalid"))


class RecordIntegrityTest(InstallerCase):
    """The backup record is untrusted data: where it points, and which manifest it recognizes, is derived and checked."""

    KINDS = ("symlink", "junction")

    def prepare_update(self):
        self.install()
        self.v1 = self.snapshot(skip_meta=True)
        self.v1_skill = (self.target / "pmc" / "SKILL.md").read_bytes()
        self.v1_manifest = sha(self.target / inst.META_DIR / inst.MANIFEST_NAME)
        for skill in ("handoff", "pmc"):
            self.edit_source(skill, "SKILL.md",
                             f"---\nname: {skill}\ndescription: Does {skill}.\n---\nV2 {skill}\nSee [r](references/a.md).\n")
        (self.source / "pmc" / "references" / "new.md").write_text("# new\n", encoding="utf-8")  # a create operation

    def installed_update(self):
        self.prepare_update()
        self.install()
        self.folder = self.target / inst.META_DIR / inst.BACKUPS_DIR / self.last_backup
        self.record_path = self.folder / inst.RECORD_NAME
        self.original = self.record_path.read_text(encoding="utf-8")
        return self.last_backup

    def write_record_text(self, data):
        self.record_path.write_text(json.dumps(data), encoding="utf-8")

    def recover(self, backup_id):
        return self.go("--recover", backup_id, "--apply")

    # ---- 1. where the record says the backup is ---------------------------------------------------------------
    def test_a_backup_location_in_the_record_is_derived_and_never_followed_outside_the_backup(self):
        backup_id = self.installed_update()
        unrelated = self.base / "unrelated.txt"
        unrelated.write_bytes(self.v1_skill)  # exactly the previous content: the old code would have restored it
        relative = os.path.relpath(unrelated, self.folder).replace("\\", "/")
        variants = {"traversal": relative, "absolute": str(unrelated), "another file's backup": "files/handoff/SKILL.md",
                    "dot-dot inside": "files/pmc/../pmc/SKILL.md", "backslashes": "files\\pmc\\SKILL.md", "empty": ""}
        for label, value in variants.items():
            with self.subTest(label):
                record = json.loads(self.original)
                next(op for op in record["ops"] if op["path"] == "pmc/SKILL.md")["backup"] = value
                self.write_record_text(record)
                before = self.snapshot()
                with Recorder() as rec:
                    code, report = self.recover(backup_id)
                self.assertEqual((code, report["result"]), (1, "invalid"), report)
                self.assertEqual(rec.touched([unrelated]), [])
                self.assertEqual(self.snapshot(), before)
        self.assertEqual((self.target / "pmc" / "SKILL.md").read_bytes() != self.v1_skill, True)

    def test_a_missing_backup_field_or_one_on_a_create_or_adopt_operation_is_invalid(self):
        backup_id = self.installed_update()
        for label, mutate in {
            "update without backup": lambda r: next(o for o in r["ops"] if o["action"] == "update").__setitem__("backup", None),
            "create with a backup": lambda r: next(o for o in r["ops"] if o["action"] == "create").__setitem__(
                "backup", "files/pmc/references/new.md"),
        }.items():
            with self.subTest(label):
                record = json.loads(self.original)
                mutate(record)
                self.write_record_text(record)
                before = self.snapshot()
                code, report = self.recover(backup_id)
                self.assertEqual((code, report["result"]), (1, "invalid"), report)
                self.assertEqual(self.snapshot(), before)

    def test_malformed_manifest_fields_in_the_record_are_invalid(self):
        backup_id = self.installed_update()
        cases = {
            "manifest backup elsewhere": lambda r: r["manifest_before"].__setitem__("backup", "../../outside.json"),
            "present is not a bool": lambda r: r["manifest_before"].__setitem__("present", "yes"),
            "before hash is not sha256": lambda r: r["manifest_before"].__setitem__("sha256", "xyz"),
            "after hash is not sha256": lambda r: r.__setitem__("manifest_after_sha256", "xyz"),
        }
        for label, mutate in cases.items():
            with self.subTest(label):
                record = json.loads(self.original)
                mutate(record)
                self.write_record_text(record)
                before = self.snapshot()
                code, report = self.recover(backup_id)
                self.assertEqual((code, report["result"]), (1, "invalid"), (label, report))
                self.assertEqual(self.snapshot(), before)

    def test_linked_pieces_of_a_backup_are_never_read_by_recovery_or_listing_real_links(self):
        backup_id = self.installed_update()
        for kind in self.KINDS:
            with self.subTest(kind=kind, piece="the backup folder"):
                external = self.base / f"ext-folder-{kind}"
                shutil.copytree(self.folder, external)
                aside = self.folder.with_name("aside")
                self.folder.rename(aside)
                reason = make_dir_link(self.folder, external, kind)
                if reason:
                    aside.rename(self.folder)
                    self.skipTest(f"{kind} could not be created here: {reason}")
                try:
                    with Recorder() as rec:
                        code, report = self.recover(backup_id)
                        listing_code, listing = self.go("--list-backups")
                    self.assertEqual((code, report["result"]), (1, "invalid"), report)
                    self.assertEqual(listing_code, 0)
                    self.assertEqual(rec.touched([external]), [])
                    self.assertNotIn("complete", [b["status"] for b in listing["backups"] if b["id"] == backup_id])
                finally:
                    remove_dir_link(self.folder)
                    aside.rename(self.folder)
            with self.subTest(kind=kind, piece="the files folder"):
                external = self.base / f"ext-files-{kind}"
                shutil.copytree(self.folder / "files", external)
                aside = self.folder / "files-aside"
                (self.folder / "files").rename(aside)
                reason = make_dir_link(self.folder / "files", external, kind)
                if reason:
                    aside.rename(self.folder / "files")
                    self.skipTest(f"{kind} could not be created here: {reason}")
                try:
                    before = self.snapshot()
                    with Recorder() as rec:
                        code, report = self.recover(backup_id)
                    self.assertEqual((code, report["result"]), (1, "invalid"), report)
                    self.assertEqual(rec.touched([external]), [])
                    self.assertEqual(self.snapshot(), before)
                finally:
                    remove_dir_link(self.folder / "files")
                    aside.rename(self.folder / "files")

    def test_linked_pieces_of_a_backup_are_never_read_by_mock(self):
        backup_id = self.installed_update()
        pieces = {"manifest.before.json": self.folder / inst.MANIFEST_BEFORE,
                  "files folder": self.folder / "files", "skill folder": self.folder / "files" / "pmc",
                  "the backup file": self.folder / "files" / "pmc" / "SKILL.md"}
        for label, piece in pieces.items():
            with self.subTest(label), self.flag_as_links(piece):
                before = self.snapshot()
                with Recorder() as rec:
                    code, report = self.recover(backup_id)
                self.assertEqual((code, report["result"]), (1, "invalid"), (label, report))
                self.assertEqual(rec.touched([piece]), [], label)
                self.assertEqual(self.snapshot(), before)

    def test_listing_does_not_cross_a_linked_backup_folder_by_mock(self):
        backup_id = self.installed_update()
        with self.flag_as_links(self.folder), Recorder() as rec:
            code, listing = self.go("--list-backups")
        self.assertEqual(code, 0)
        self.assertEqual(rec.touched([self.record_path]), [])
        self.assertTrue(all(b["status"] != "complete" for b in listing["backups"] if b["id"] == backup_id))

    # ---- 2. the manifest that the install itself writes --------------------------------------------------------
    def test_the_initial_record_already_names_the_manifest_the_install_will_write(self):
        self.prepare_update()
        with mock.patch.object(inst, "write_record", side_effect=OSError("record store broke")):
            code, report = self.go("--apply")
        self.assertEqual((code, report["result"]), (2, "failed"), report)
        record = json.loads((self.target / inst.META_DIR / inst.BACKUPS_DIR / report["applied"]["backup_id"] /
                             inst.RECORD_NAME).read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "applying")  # no later update of the record ever succeeded
        self.assertEqual(record["manifest_after_sha256"], sha(self.target / inst.META_DIR / inst.MANIFEST_NAME))

    def test_recovery_works_when_every_later_record_update_fails_after_the_manifest_was_written(self):
        self.prepare_update()
        with mock.patch.object(inst, "write_record", side_effect=OSError("record store broke")):
            code, report = self.go("--apply")
        self.assertEqual((code, report["applied"]["manifest"]), (2, "written"))
        code, done = self.recover(report["applied"]["backup_id"])
        self.assertEqual(code, 0, done)
        self.assertEqual(self.snapshot(skip_meta=True), self.v1)
        self.assertEqual(sha(self.target / inst.META_DIR / inst.MANIFEST_NAME), self.v1_manifest)

    def test_the_same_for_a_first_install_where_there_was_no_manifest(self):
        pre = self.snapshot()
        with mock.patch.object(inst, "write_record", side_effect=OSError("record store broke")):
            code, report = self.go("--apply")
        self.assertEqual(code, 2, report)
        code, done = self.recover(report["applied"]["backup_id"])
        self.assertEqual(code, 0, done)
        self.assertFalse((self.target / inst.META_DIR / inst.MANIFEST_NAME).exists())
        self.assertEqual(self.snapshot(skip_meta=True), pre)

    def test_a_failure_before_the_manifest_is_written_is_recoverable_even_if_the_record_never_updates(self):
        self.prepare_update()
        real = inst.sync._write_replacing

        def failing(dest, data):
            if Path(dest).name == inst.MANIFEST_NAME:
                raise OSError("manifest failure")
            return real(dest, data)

        with mock.patch.object(inst.sync, "_write_replacing", failing), \
                mock.patch.object(inst, "write_record", side_effect=OSError("record store broke")):
            code, report = self.go("--apply")
        self.assertEqual((code, report["applied"]["manifest"]), (2, "not written"))
        code, done = self.recover(report["applied"]["backup_id"])
        self.assertEqual(code, 0, done)
        self.assertEqual(self.snapshot(skip_meta=True), self.v1)
        self.assertEqual(sha(self.target / inst.META_DIR / inst.MANIFEST_NAME), self.v1_manifest)

    def test_a_manifest_changed_afterwards_still_blocks_recovery_even_after_a_record_failure(self):
        self.prepare_update()
        with mock.patch.object(inst, "write_record", side_effect=OSError("record store broke")):
            _, report = self.go("--apply")
        manifest_path = self.target / inst.META_DIR / inst.MANIFEST_NAME
        data = self.manifest()
        data["files"]["pmc/later-note.md"] = "c" * 64          # the user (or a later tool) changed it afterwards
        manifest_path.write_text(json.dumps(data), encoding="utf-8")
        before = self.snapshot()
        code, result = self.recover(report["applied"]["backup_id"])
        self.assertEqual((code, result["result"]), (1, "conflict"), result)
        self.assertIn("manifest", " ".join(result["conflicts"]))
        self.assertEqual(self.snapshot(), before)

    def test_an_unrelated_current_manifest_is_never_accepted_as_the_one_the_install_wrote(self):
        backup_id = self.installed_update()
        manifest_path = self.target / inst.META_DIR / inst.MANIFEST_NAME
        manifest_path.write_text(json.dumps({"format_version": 1, "files": {}}), encoding="utf-8")
        before = self.snapshot()
        code, report = self.recover(backup_id)
        self.assertEqual((code, report["result"]), (1, "conflict"), report)
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
