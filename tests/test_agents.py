"""Behavior tests for the agents support of tools/install_skills.py, tools/doctor.py and tools/validate_skills.py.

Everything happens in temporary directories with fictitious agents. The personal folders (~/.claude/skills,
~/.claude/agents) are never used as a fixture, and no test can start Claude or any process: subprocess is
replaced by a function that fails the test. Real directory links are created where the environment allows it;
a kind that cannot be created is reported as a skipped subtest, never as run.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import doctor  # noqa: E402
import install_skills as inst  # noqa: E402
import validate_skills as vs  # noqa: E402
from test_install_skills import (Recorder, make_collection, make_dir_link, make_skill, norm,  # noqa: E402
                                 remove_dir_link, sha)

if inst.vs is None or inst.sync is None:  # pragma: no cover
    raise unittest.SkipTest("validate_skills is not importable")

AGENTS = vs.AGENT_FILES


def agent_text(name: str, body: str = "Body of the agent.", fields: str | None = None) -> str:
    stem = name[:-3]
    head = fields if fields is not None else f"name: {stem}\ndescription: Does {stem}.\ntools: Read, Grep\nmodel: inherit\n"
    return f"---\n{head}---\n{body}\n"


def make_agents(root: Path, body: str = "Body of the agent.") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name in AGENTS:
        (root / name).write_text(agent_text(name, body), encoding="utf-8")
    return root


_REAL_RUN = subprocess.run
_REAL_POPEN = subprocess.Popen


def no_processes(*args, **kwargs):
    """Fail on any process, except the one built-in `mklink /J` that creates a fixture junction."""
    argv = args[0] if args else kwargs.get("args")
    if isinstance(argv, list) and argv[:3] == ["cmd", "/c", "mklink"]:
        with mock.patch.object(subprocess, "Popen", _REAL_POPEN):
            return _REAL_RUN(*args, **kwargs)
    raise AssertionError("a test must never start a process (no real Claude, no tool)")


class AgentsBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(os.path.realpath(self.tmp.name))
        patches = [mock.patch.object(subprocess, name, no_processes) for name in ("run", "Popen", "call", "check_output")]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.skills_source = make_collection(self.base / "source skills")
        self.agents_source = make_agents(self.base / "source agents")
        self.skills = self.base / "My Skills"
        self.skills.mkdir()
        self.agents = self.base / "My Agents"
        self.agents.mkdir()

    # ---- helpers ------------------------------------------------------------------------------------------
    def go(self, *args, skills=False, agents=True, fmt="json"):
        argv = []
        if skills:
            argv += ["--target", str(self.skills), "--source-root", str(self.skills_source)]
        if agents:
            argv += ["--agents-target", str(self.agents), "--agents-source-root", str(self.agents_source)]
        out = io.StringIO()
        with redirect_stdout(out):
            code = inst.main([*argv, "--format", fmt, *args])
        return code, (json.loads(out.getvalue()) if fmt == "json" else out.getvalue())

    def install(self, **kw):
        code, report = self.go("--apply", **kw)
        self.assertEqual(code, 0, report)
        return report

    def snapshot(self, root):
        return {p.relative_to(root).as_posix(): (sha(p) if p.is_file() else "<dir>") for p in sorted(root.rglob("*"))}

    def agents_manifest(self):
        return json.loads((self.agents / inst.META_DIR / inst.MANIFEST_NAME).read_text(encoding="utf-8"))

    def edit_source(self, name, text):
        (self.agents_source / name).write_text(text, encoding="utf-8")

    def agent_rows(self, report):
        node = report["agents"] if "agents" in report else report
        return {row["path"]: row["state"] for row in node["skills"]["agents"]["files"]}


class FreshInstallTest(AgentsBase):
    def test_preview_writes_nothing_and_apply_installs_exactly_the_inventory(self):
        before = self.snapshot(self.agents)
        code, report = self.go()
        self.assertEqual(code, 0)
        self.assertEqual(self.agent_rows(report), {name: "new" for name in AGENTS})
        self.assertEqual(self.snapshot(self.agents), before)  # preview: nothing written
        self.install()
        files = sorted(p.name for p in self.agents.iterdir())
        self.assertEqual(files, sorted(list(AGENTS) + [inst.META_DIR]))
        for name in AGENTS:
            self.assertEqual(sha(self.agents / name), sha(self.agents_source / name))
        manifest = self.agents_manifest()
        self.assertEqual(manifest["kind"], "agents")
        self.assertEqual(sorted(manifest["files"]), sorted(AGENTS))

    def test_second_run_is_identical_and_writes_nothing(self):
        self.install()
        before = self.snapshot(self.agents)
        code, report = self.go("--apply")
        self.assertEqual(code, 0)
        self.assertEqual(set(self.agent_rows(report).values()), {"identical"})
        self.assertIsNone(report["agents"]["applied"]["backup_id"])
        self.assertEqual(self.snapshot(self.agents), before)

    def test_text_output_names_the_inventory_and_the_limit(self):
        code, text = self.go(fmt="text")
        self.assertEqual(code, 0)
        self.assertIn("Agents (explicit inventory of seven files", text)
        self.assertIn("new       pmc-qa.md", text)

    def test_nothing_is_derived_from_the_skills_target(self):
        sibling = self.base / "agents"          # where a guess from <skills>/../agents would land
        sibling.mkdir()
        (sibling / "keep.md").write_text("mine", encoding="utf-8")
        make_skill(self.skills, "synced", body="Not ours")
        before_sibling = self.snapshot(sibling)
        code, report = self.go("--apply", skills=True, agents=False)
        self.assertEqual(code, 0)
        self.assertNotIn("agents", report)  # skills-only report keeps its earlier shape
        self.assertEqual(self.snapshot(sibling), before_sibling)
        self.assertEqual(list(self.agents.iterdir()), [])  # not even the explicit folder: it was not requested


class UpdateAdoptConflictTest(AgentsBase):
    def test_update_keeps_a_backup_that_is_not_an_agent_file(self):
        self.install()
        self.edit_source("pmc-qa.md", agent_text("pmc-qa.md", "Changed body."))
        code, report = self.go("--apply")
        self.assertEqual(code, 0)
        self.assertEqual(self.agent_rows(report)["pmc-qa.md"], "update")
        backup_id = report["agents"]["applied"]["backup_id"]
        folder = self.agents / inst.META_DIR / inst.BACKUPS_DIR / backup_id / "files"
        self.assertEqual([p.name for p in folder.iterdir()], ["pmc-qa.md.bak"])
        self.assertEqual(sha(self.agents / "pmc-qa.md"), sha(self.agents_source / "pmc-qa.md"))
        self.assertEqual(self.agent_rows(self.go()[1])["pmc-qa.md"], "identical")

    def test_adoption_of_identical_files_without_a_record(self):
        for name in AGENTS[:3]:
            shutil.copyfile(self.agents_source / name, self.agents / name)
        code, report = self.go()
        rows = self.agent_rows(report)
        self.assertEqual([rows[n] for n in AGENTS[:3]], ["adopt"] * 3)
        self.assertEqual([rows[n] for n in AGENTS[3:]], ["new"] * 4)
        self.install()
        self.assertEqual(sorted(self.agents_manifest()["files"]), sorted(AGENTS))

    def test_a_different_file_without_a_record_is_a_conflict_and_blocks_everything(self):
        (self.agents / "pmc-qa.md").write_text(agent_text("pmc-qa.md", "Mine."), encoding="utf-8")
        before_agents, before_skills = self.snapshot(self.agents), self.snapshot(self.skills)
        code, report = self.go("--apply", skills=True)
        self.assertEqual(code, 1)
        self.assertEqual(report["result"], "conflict")
        self.assertTrue(report["agents"]["conflicts"])
        self.assertEqual(self.snapshot(self.agents), before_agents)
        self.assertEqual(self.snapshot(self.skills), before_skills)  # the skills were not installed either

    def test_user_modification_after_install_is_never_overwritten(self):
        self.install()
        mine = agent_text("pmc-qa.md", "My edit.")
        (self.agents / "pmc-qa.md").write_text(mine, encoding="utf-8")
        self.edit_source("pmc-qa.md", agent_text("pmc-qa.md", "New upstream."))
        code, report = self.go("--apply")
        self.assertEqual(code, 1)
        self.assertEqual((self.agents / "pmc-qa.md").read_text(encoding="utf-8"), mine)
        self.assertIn("modified since the last install", report["agents"]["conflicts"][0])

    def test_neighbors_are_intact_not_listed_and_not_read(self):
        neighbor = self.agents / "other-agent.md"
        retired = self.agents / "pmc-old.md"
        neighbor.write_text("---\nname: other-agent\n---\nsecret neighbor\n", encoding="utf-8")
        retired.write_text("old", encoding="utf-8")
        folder = self.agents / "team"
        folder.mkdir()
        (folder / "x.md").write_text("x", encoding="utf-8")
        before = {p: sha(p) for p in (neighbor, retired, folder / "x.md")}
        with Recorder() as rec:
            self.install()
            self.go("--apply")
        self.assertEqual({p: sha(p) for p in before}, before)
        self.assertEqual(rec.touched([neighbor, retired, folder]), [])
        self.assertNotIn(norm(self.agents), rec.paths)  # the folder itself is never listed or opened
        report = self.go()[1]
        self.assertNotIn("other-agent", json.dumps(report))
        self.assertNotIn("pmc-old", json.dumps(report))

    def test_a_retired_agent_is_never_deleted(self):
        self.install()
        manifest = self.agents_manifest()
        self.assertNotIn("pmc-gone.md", manifest["files"])  # the inventory is fixed: nothing is "retired" here
        (self.agents / "pmc-gone.md").write_text("old release", encoding="utf-8")
        self.go("--apply")
        self.assertTrue((self.agents / "pmc-gone.md").is_file())


class PreviousInstallationTest(AgentsBase):
    def test_skills_manifest_is_unchanged_by_an_agents_only_run_and_keeps_its_format(self):
        make_skill(self.skills, "synced", body="Not ours")
        code, report = self.go("--apply", skills=True, agents=False)
        self.assertEqual(code, 0, report)
        manifest_path = self.skills / inst.META_DIR / inst.MANIFEST_NAME
        before_bytes = manifest_path.read_bytes()
        before_skills = self.snapshot(self.skills)
        self.assertNotIn("kind", json.loads(before_bytes))
        self.install()  # agents only
        self.assertEqual(manifest_path.read_bytes(), before_bytes)
        self.assertEqual(self.snapshot(self.skills), before_skills)

    def test_combined_run_keeps_the_record_of_adopted_skills(self):
        self.go("--apply", skills=True, agents=False)
        recorded = json.loads((self.skills / inst.META_DIR / inst.MANIFEST_NAME).read_text(encoding="utf-8"))["files"]
        (self.skills_source / "pmc" / "references" / "a.md").write_text("# changed\n", encoding="utf-8")
        code, report = self.go("--apply", skills=True)
        self.assertEqual(code, 0, report)
        after = json.loads((self.skills / inst.META_DIR / inst.MANIFEST_NAME).read_text(encoding="utf-8"))["files"]
        self.assertEqual(set(after), set(recorded))  # no registered skill file was lost
        self.assertNotEqual(after["pmc/references/a.md"], recorded["pmc/references/a.md"])
        self.assertEqual(sorted(self.agents_manifest()["files"]), sorted(AGENTS))
        self.assertNotEqual(report["agents"]["applied"]["backup_id"], report["applied"]["backup_id"])

    def test_skills_only_behavior_is_unchanged(self):
        code, report = self.go("--apply", skills=True, agents=False)
        self.assertEqual(code, 0)
        self.assertNotIn("agents", report)
        self.assertEqual(sorted(report["skills"]), sorted(inst.SKILLS))
        self.assertFalse((self.agents / inst.META_DIR).exists())

    def test_the_two_manifests_are_not_interchangeable(self):
        self.go("--apply", skills=True)
        shutil.copytree(self.agents / inst.META_DIR, self.base / "agents-meta")
        shutil.rmtree(self.skills / inst.META_DIR)
        shutil.copytree(self.agents / inst.META_DIR, self.skills / inst.META_DIR)  # an agents manifest in skills
        before = self.snapshot(self.skills)
        code, report = self.go("--apply", skills=True, agents=False)
        self.assertEqual(code, 1)
        self.assertTrue(any("manifest" in m for m in report["invalid"]))
        self.assertEqual(self.snapshot(self.skills), before)


class InvalidPathsTest(AgentsBase):
    def write_manifest(self, files):
        meta = self.agents / inst.META_DIR
        meta.mkdir(exist_ok=True)
        (meta / inst.MANIFEST_NAME).write_text(json.dumps({"format_version": 1, "kind": "agents", "files": files}),
                                               encoding="utf-8")

    def test_manifest_paths_outside_the_inventory_are_invalid_and_nothing_is_written(self):
        digest = "0" * 64
        for bad in ("../x.md", "sub/pmc-qa.md", "other.md", "C:/x.md", "/abs.md", "back\\slash.md", "pmc-qa.md/..",
                    "pmc-qa.md.bak", ""):
            with self.subTest(path=bad):
                self.write_manifest({bad: digest})
                before = self.snapshot(self.agents)
                code, report = self.go("--apply")
                self.assertEqual(code, 1)
                self.assertTrue(report["agents"]["invalid"])
                self.assertEqual(self.snapshot(self.agents), before)

    def test_manifest_with_a_bad_hash_or_a_wrong_kind_is_invalid(self):
        self.write_manifest({"pmc-qa.md": "nothex"})
        self.assertEqual(self.go()[0], 1)
        meta = self.agents / inst.META_DIR / inst.MANIFEST_NAME
        meta.write_text(json.dumps({"format_version": 1, "files": {}}), encoding="utf-8")  # no kind: a skills manifest
        self.assertEqual(self.go()[0], 1)

    def test_target_must_exist_and_the_two_targets_must_not_overlap(self):
        shutil.rmtree(self.agents)
        code, report = self.go()
        self.assertEqual(code, 1)
        self.assertFalse(self.agents.exists())  # never created on the user's behalf
        self.agents.mkdir()
        for inner, outer in ((self.skills / "agents", self.skills), (self.skills, self.skills)):
            inner.mkdir(exist_ok=True)
            with self.subTest(inner=inner.name):
                self.agents = inner
                code, report = self.go("--apply", skills=True)
                self.assertEqual(code, 1)
                self.assertTrue(any("same folder" in m for m in report["agents"]["invalid"]))
                self.assertFalse((self.skills / inst.META_DIR).exists())

    def test_source_problems_block_without_writing(self):
        (self.agents_source / "pmc-qa.md").write_text("no frontmatter\n", encoding="utf-8")
        code, report = self.go("--apply")
        self.assertEqual(code, 1)
        self.assertTrue(any("pmc-qa.md" in m for m in report["agents"]["invalid"]))
        self.assertEqual(list(self.agents.iterdir()), [])
        (self.agents_source / "pmc-qa.md").unlink()
        code, report = self.go("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(list(self.agents.iterdir()), [])

    def test_target_equal_to_source_is_refused(self):
        self.agents = self.agents_source
        code, report = self.go()
        self.assertEqual(code, 1)

    def test_no_target_at_all_is_a_usage_error(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            inst.main([])
        self.assertEqual(raised.exception.code, 2)


class LinksTest(AgentsBase):
    def test_a_linked_agents_folder_is_rejected_before_anything_is_read_or_written(self):
        real = self.base / "real agents"
        real.mkdir()
        (real / "pmc-qa.md").write_text("mine", encoding="utf-8")
        link = self.base / "linked agents"
        for kind in ("symlink", "junction"):
            with self.subTest(kind=kind):
                problem = make_dir_link(link, real, kind)
                if problem:
                    self.skipTest(f"{kind} cannot be created here: {problem}")
                try:
                    self.agents = link
                    with Recorder() as rec:
                        code, report = self.go("--apply")
                    self.assertEqual(code, 1)
                    self.assertEqual((real / "pmc-qa.md").read_text(encoding="utf-8"), "mine")
                    self.assertEqual(sorted(p.name for p in real.iterdir()), ["pmc-qa.md"])
                    self.assertEqual(rec.touched([real]), [])
                finally:
                    remove_dir_link(link)

    def test_a_linked_agent_file_a_linked_metadata_folder_and_a_linked_source_are_rejected(self):
        self.install()
        before = self.snapshot(self.agents)
        link_file = norm(self.agents / "pmc-qa.md")
        real = vs.is_link
        with mock.patch.object(inst.vs, "is_link", lambda p: norm(p) == link_file or real(p)), \
                mock.patch.object(doctor.vs, "is_link", lambda p: norm(p) == link_file or real(p)):
            code, report = self.go("--apply")
        self.assertEqual(code, 1)
        self.assertTrue(any("link" in m for m in report["agents"]["invalid"]))
        self.assertEqual(self.snapshot(self.agents), before)
        meta = norm(self.agents / inst.META_DIR)
        with mock.patch.object(inst.vs, "is_link", lambda p: norm(p) == meta or real(p)):
            code, _ = self.go("--apply")
        self.assertEqual(code, 1)
        source = norm(self.agents_source)
        with mock.patch.object(inst.vs, "is_link", lambda p: norm(p) == source or real(p)), \
                mock.patch.object(doctor.vs, "is_link", lambda p: norm(p) == source or real(p)):
            code, report = self.go("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(self.snapshot(self.agents), before)


class RecoveryTest(AgentsBase):
    def make_update(self):
        self.install()
        old = (self.agents / "pmc-qa.md").read_bytes()
        self.edit_source("pmc-qa.md", agent_text("pmc-qa.md", "Second version."))
        report = self.install()
        return old, report["agents"]["applied"]["backup_id"]

    def recover(self, backup_id, *args, kind="agents", target=None):
        out = io.StringIO()
        with redirect_stdout(out):
            code = inst.main(["--kind", kind, "--agents-target", str(self.agents), "--target", str(target or self.skills),
                              "--recover", backup_id, "--format", "json", *args])
        return code, json.loads(out.getvalue())

    def test_list_and_recover_restore_the_previous_file(self):
        old, backup_id = self.make_update()
        out = io.StringIO()
        with redirect_stdout(out):
            inst.main(["--agents-target", str(self.agents), "--kind", "agents", "--list-backups", "--format", "json"])
        listed = json.loads(out.getvalue())["backups"]
        self.assertIn(backup_id, [item["id"] for item in listed])
        code, report = self.recover(backup_id)  # preview
        self.assertEqual(code, 0, report)
        self.assertEqual({a["path"]: a["do"] for a in report["actions"]}["pmc-qa.md"], "restore")
        self.assertNotEqual((self.agents / "pmc-qa.md").read_bytes(), old)
        code, report = self.recover(backup_id, "--apply")
        self.assertEqual(code, 0, report)
        self.assertEqual((self.agents / "pmc-qa.md").read_bytes(), old)
        self.assertEqual(report["kind"], "agents")

    def test_recover_does_not_overwrite_a_later_change(self):
        _old, backup_id = self.make_update()
        mine = agent_text("pmc-qa.md", "Mine after the update.")
        (self.agents / "pmc-qa.md").write_text(mine, encoding="utf-8")
        code, report = self.recover(backup_id, "--apply")
        self.assertEqual(code, 1)
        self.assertEqual((self.agents / "pmc-qa.md").read_text(encoding="utf-8"), mine)

    def test_first_install_recovery_removes_only_what_it_created(self):
        report = self.install()
        backup_id = report["agents"]["applied"]["backup_id"]
        (self.agents / "other-agent.md").write_text("neighbor", encoding="utf-8")
        code, _ = self.recover(backup_id, "--apply")
        self.assertEqual(code, 0)
        left = sorted(p.name for p in self.agents.iterdir() if p.name != inst.META_DIR)
        self.assertEqual(left, ["other-agent.md"])

    def test_a_backup_of_the_other_kind_or_with_escaping_paths_is_invalid(self):
        _old, backup_id = self.make_update()
        self.go("--apply", skills=True, agents=False)
        skills_backup = None
        for item in inst.list_backups(self.skills):
            skills_backup = item["id"]
        code, report = self.recover(skills_backup, kind="agents")  # a skills backup id on the agents target
        self.assertEqual(code, 1)
        code, report = self.recover(backup_id, kind="skills")       # an agents backup id on the skills target
        self.assertEqual(code, 1)
        record_path = self.agents / inst.META_DIR / inst.BACKUPS_DIR / backup_id / inst.RECORD_NAME
        original = record_path.read_text(encoding="utf-8")
        record = json.loads(original)
        for label, mutate in (
            ("path escapes", lambda r: r["ops"][0].__setitem__("path", "../outside.md")),
            ("path outside the inventory", lambda r: r["ops"][0].__setitem__("path", "other.md")),
            ("backup location from the record", lambda r: r["ops"][0].__setitem__("backup", "../../../x.bak")),
            ("created dirs", lambda r: r.__setitem__("created_dirs", ["pmc"])),
            ("wrong kind", lambda r: r.__setitem__("kind", "skills")),
        ):
            with self.subTest(label):
                data = json.loads(original)
                update = next(op for op in data["ops"] if op["action"] == "update")
                data["ops"] = [update]
                mutate(data)
                record_path.write_text(json.dumps(data), encoding="utf-8")
                before = self.snapshot(self.agents)
                code, report = self.recover(backup_id, "--apply")
                self.assertEqual(code, 1, report)
                self.assertEqual(self.snapshot(self.agents), before)
        record_path.write_text(original, encoding="utf-8")

    def test_a_linked_backup_folder_is_rejected(self):
        old, backup_id = self.make_update()
        backups = self.agents / inst.META_DIR / inst.BACKUPS_DIR
        moved = self.base / "moved backup"
        (backups / backup_id).rename(moved)
        problem = make_dir_link(backups / backup_id, moved, "junction")
        if problem:
            self.skipTest(f"a junction cannot be created here: {problem}")
        try:
            before = self.snapshot(self.agents)
            with Recorder() as rec:
                code, report = self.recover(backup_id, "--apply")
            self.assertEqual(code, 1, report)
            self.assertEqual(rec.touched([moved]), [])  # nothing was read through the link
            self.assertNotEqual((self.agents / "pmc-qa.md").read_bytes(), old)
        finally:
            remove_dir_link(backups / backup_id)

    def test_recover_kind_agents_needs_the_agents_target(self):
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            inst.main(["--target", str(self.skills), "--kind", "agents", "--list-backups"])
        self.assertEqual(raised.exception.code, 2)


class FailurePreparingBackupTest(AgentsBase):
    """A failure preparing a backup must end in a structured report with exit 2, never in a raised exception."""

    def fail_mkdir_under(self, folder):
        prefix = norm(folder)
        real = os.mkdir

        def mkdir(path, *args, **kwargs):
            if norm(path) == prefix or norm(path).startswith(prefix + os.sep):
                raise PermissionError(13, "denied by the test")
            return real(path, *args, **kwargs)

        return mock.patch.object(os, "mkdir", mkdir)

    def test_first_destination_fails_nothing_is_written_and_the_second_is_not_attempted(self):
        with self.fail_mkdir_under(self.skills):
            code, report = self.go("--apply", skills=True)
        self.assertEqual(code, 2)
        self.assertEqual(report["result"], "failed")
        self.assertEqual(report["failure"]["target"], "skills")
        self.assertEqual(report["failure"]["applied"], {})
        self.assertEqual(report["failure"]["not_attempted"], ["agents"])
        self.assertEqual(report["failure"]["recovery"], [])
        self.assertFalse(report["failure"]["automatic_rollback"])
        self.assertIn("PermissionError", report["applied"]["error"])
        self.assertTrue(report["agents"]["applied"]["not_attempted"])
        self.assertEqual(report["notes"][0], "Nothing was written.")
        self.assertEqual([p for p in self.skills.iterdir()], [])
        self.assertEqual([p for p in self.agents.iterdir()], [])

    def test_second_destination_fails_after_the_first_was_applied(self):
        with self.fail_mkdir_under(self.agents):
            code, report = self.go("--apply", skills=True)
        self.assertEqual(code, 2)
        failure = report["failure"]
        self.assertEqual((failure["target"], failure["not_attempted"]), ("agents", []))
        backup_id = report["applied"]["backup_id"]
        self.assertEqual(failure["applied"], {"skills": backup_id})
        self.assertIn("--recover " + backup_id, failure["recovery"][0])
        self.assertNotIn("--kind agents", failure["recovery"][0])
        self.assertIn("PermissionError", report["agents"]["applied"]["error"])
        self.assertEqual(len(report["agents"]["applied"]["pending"]), 7)
        self.assertNotEqual(report["notes"][0], "Nothing was written.")  # skills were written: never claimed otherwise
        self.assertIn("no automatic rollback", report["notes"][0].lower())
        # the first target stays applied, with its manifest; the second is untouched
        manifest = json.loads((self.skills / inst.META_DIR / inst.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["files"]), sum(1 for p in self.skills_source.rglob("*") if p.is_file()))
        self.assertEqual(sorted(p.name for p in self.skills.iterdir() if p.name != inst.META_DIR), sorted(inst.SKILLS))
        self.assertEqual([p.name for p in self.agents.iterdir() if p.name in AGENTS], [])
        self.assertFalse((self.agents / inst.META_DIR / inst.MANIFEST_NAME).exists())
        # recovery of the applied target works and respects a later edit of the user
        mine = self.skills / "pmc" / "references" / "a.md"
        original = mine.read_text(encoding="utf-8")
        mine.write_text("# my edit after the failure\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            blocked = inst.main(["--target", str(self.skills), "--recover", backup_id, "--apply", "--format", "json"])
        self.assertEqual(blocked, 1)  # a conflict: nothing is reverted over the user's edit
        self.assertEqual(mine.read_text(encoding="utf-8"), "# my edit after the failure\n")
        mine.write_text(original, encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(inst.main(["--target", str(self.skills), "--recover", backup_id, "--apply"]), 0)
        self.assertEqual(sorted(p.name for p in self.skills.iterdir() if p.name != inst.META_DIR), [])

    def test_text_report_names_the_target_the_applied_backup_and_the_absence_of_rollback(self):
        with self.fail_mkdir_under(self.agents):
            code, text = self.go("--apply", skills=True, fmt="text")
        self.assertEqual(code, 2)
        self.assertIn("FAILED in the agents target", text)
        self.assertIn("Already applied in the skills target", text)
        self.assertIn("--recover", text)
        self.assertIn("No automatic rollback", text)
        self.assertIn("Result: FAILED (exit 2)", text)

    def test_agents_only_failure_is_structured_too(self):
        with self.fail_mkdir_under(self.agents):
            code, report = self.go("--apply")
        self.assertEqual(code, 2)
        self.assertEqual(report["failure"]["target"], "agents")
        self.assertEqual(report["agents"]["notes"][0], "Nothing was written.")
        self.assertEqual([p for p in self.agents.iterdir()], [])

    def test_a_blocked_second_target_after_a_write_is_a_failure_not_nothing_written(self):
        real = inst.prepare_backup

        def prepare(target, plan):
            if plan.get("kind") == "agents":
                raise inst.Stop("metadata preflight failed by the test", inst.EXIT_BLOCKED)
            return real(target, plan)

        with mock.patch.object(inst, "prepare_backup", prepare):
            code, report = self.go("--apply", skills=True)
        self.assertEqual(code, 2)
        self.assertEqual(report["result"], "failed")
        self.assertEqual(report["failure"]["target"], "agents")
        self.assertTrue(report["failure"]["recovery"])
        self.assertNotEqual(report["notes"][0], "Nothing was written.")


class LinkedSourceAncestorTest(AgentsBase):
    def test_a_normal_source_inside_a_linked_parent_is_rejected_before_it_is_read(self):
        real_parent = self.base / "real parent"
        shutil.copytree(self.agents_source, real_parent / "source agents")
        link = self.base / "linked parent"
        done = False
        for kind in ("symlink", "junction"):
            problem = make_dir_link(link, real_parent, kind)
            if problem:
                continue
            done = True
            try:
                self.agents_source = link / "source agents"
                self.assertTrue(self.agents_source.is_dir())  # it looks like an ordinary directory
                with Recorder() as rec:
                    code, report = self.go("--apply")
                self.assertEqual(code, 1)
                self.assertTrue(any("link" in m for m in report["agents"]["invalid"]), report["agents"]["invalid"])
                self.assertEqual(rec.touched([link, real_parent]), [])  # nothing under it was opened or listed
                self.assertEqual(list(self.agents.iterdir()), [])        # the target was not written
            finally:
                remove_dir_link(link)
            break
        if not done:
            self.skipTest("no kind of directory link can be created here")

    def test_the_check_also_covers_a_mocked_link_in_the_middle_of_the_path(self):
        nested = self.base / "outer" / "inner"
        nested.mkdir(parents=True)
        source = make_agents(nested / "agents")
        self.agents_source = source
        outer = norm(self.base / "outer")
        real = vs.is_link
        with mock.patch.object(vs, "is_link", lambda p: norm(p) == outer or real(p)), Recorder() as rec:
            code, report = self.go("--apply")
        self.assertEqual(code, 1)
        self.assertEqual(rec.touched([source]), [])
        self.assertEqual(list(self.agents.iterdir()), [])


class LinkedSkillsSourceAncestorTest(AgentsBase):
    def go_skills(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = inst.main(["--target", str(self.skills), "--source-root", str(self.skills_source),
                              "--apply", "--format", "json"])
        return code, json.loads(out.getvalue())

    def test_a_normal_skills_source_inside_a_linked_parent_is_rejected_without_reads_or_writes(self):
        real_parent = self.base / "real skills parent"
        shutil.copytree(self.skills_source, real_parent / "source skills")
        link = self.base / "linked skills parent"
        for kind in ("symlink", "junction"):
            if make_dir_link(link, real_parent, kind):
                continue
            try:
                self.skills_source = link / "source skills"
                self.assertTrue(self.skills_source.is_dir())
                with Recorder() as rec:
                    code, report = self.go_skills()
                self.assertEqual(code, 1)
                self.assertTrue(any("link" in m for m in report["invalid"]), report["invalid"])
                self.assertEqual(rec.touched([link, real_parent]), [])
                self.assertEqual(list(self.skills.iterdir()), [])
            finally:
                remove_dir_link(link)
            return
        self.skipTest("no kind of directory link can be created here")

    def test_a_mocked_link_in_the_middle_of_the_skills_source_path(self):
        nested = self.base / "outer2" / "inner"
        source = make_collection(nested / "skills")
        self.skills_source = source
        outer = norm(self.base / "outer2")
        real = vs.is_link
        with mock.patch.object(vs, "is_link", lambda p: norm(p) == outer or real(p)), Recorder() as rec:
            code, report = self.go_skills()
        self.assertEqual(code, 1)
        self.assertEqual(rec.touched([source]), [])
        self.assertEqual(list(self.skills.iterdir()), [])


class DoctorAgentsTest(AgentsBase):
    def setUp(self):
        super().setUp()
        self.installed_skills = make_collection(self.base / "installed skills")

    def run_doctor(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = doctor.main(["--installed-root", str(self.installed_skills), "--format", "json",
                                "--source-root", str(self.skills_source), *args])
        return code, json.loads(out.getvalue())

    def checks(self, report, scope_prefix="agent:"):
        return [c for c in report["checks"] if c["scope"].startswith(scope_prefix)]

    def test_skills_only_report_is_unchanged(self):
        code, report = self.run_doctor()
        self.assertEqual(code, 0)
        self.assertNotIn("agents", report)
        self.assertEqual(self.checks(report), [])

    def test_compare_identical_agents_verifies_integrity(self):
        self.install()
        code, report = self.run_doctor("--agents-installed-root", str(self.agents),
                                       "--agents-source-root", str(self.agents_source))
        self.assertEqual(code, 0, report["summary"])
        self.assertTrue(report["integrity_verified"])
        self.assertTrue(report["agents"]["compared"])
        names = {(c["scope"], c["name"], c["status"]) for c in self.checks(report)}
        for stem in (n[:-3] for n in AGENTS):
            for name in ("presence.installed", "presence.source", "structure.installed", "structure.source",
                         "inventory.compare"):
                self.assertIn((f"agent:{stem}", name, "pass"), names)

    def test_installed_only_distinguishes_presence_and_structure_but_claims_no_integrity(self):
        self.install()
        out = io.StringIO()
        with redirect_stdout(out):
            code = doctor.main(["--installed-root", str(self.installed_skills), "--installed-only", "--format", "json",
                                "--agents-installed-root", str(self.agents)])
        report = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertFalse(report["integrity_verified"])
        compare = [c for c in self.checks(report) if c["name"] == "inventory.compare"]
        self.assertEqual({c["status"] for c in compare}, {"not_applicable"})
        self.assertEqual(len(compare), 7)

    def test_missing_different_and_invalid_agents_are_reported_apart(self):
        self.install()
        (self.agents / "pmc-qa.md").unlink()
        (self.agents / "pmc-security.md").write_text(agent_text("pmc-security.md", "Edited."), encoding="utf-8")
        (self.agents / "pmc-backend.md").write_text("no frontmatter\n", encoding="utf-8")
        code, report = self.run_doctor("--agents-installed-root", str(self.agents),
                                       "--agents-source-root", str(self.agents_source))
        self.assertEqual(code, 1)
        self.assertFalse(report["integrity_verified"])
        by = {(c["scope"], c["name"]): c for c in self.checks(report)}
        self.assertEqual(by[("agent:pmc-qa", "presence.installed")]["status"], "fail")
        self.assertEqual(by[("agent:pmc-qa", "structure.installed")]["status"], "skipped")
        self.assertEqual(by[("agent:pmc-security", "inventory.compare")]["status"], "fail")
        self.assertEqual(by[("agent:pmc-security", "structure.installed")]["status"], "pass")
        self.assertEqual(by[("agent:pmc-backend", "structure.installed")]["status"], "fail")
        self.assertEqual(by[("agent:pmc-backend", "presence.installed")]["status"], "pass")

    def test_neighbors_are_not_listed_or_read_and_links_are_not_followed(self):
        self.install()
        neighbor = self.agents / "other-agent.md"
        neighbor.write_text("neighbor", encoding="utf-8")
        link = norm(self.agents / "pmc-ux-ui.md")
        real = vs.is_link
        with Recorder() as rec:
            self.run_doctor("--agents-installed-root", str(self.agents), "--agents-source-root", str(self.agents_source))
        self.assertEqual(rec.touched([neighbor]), [])
        self.assertNotIn(norm(self.agents), rec.paths)
        with mock.patch.object(doctor.vs, "is_link", lambda p: norm(p) == link or real(p)):
            code, report = self.run_doctor("--agents-installed-root", str(self.agents),
                                           "--agents-source-root", str(self.agents_source))
        self.assertEqual(code, 1)
        self.assertIn("link", {(c["scope"], c["name"]): c for c in self.checks(report)}[
            ("agent:pmc-ux-ui", "presence.installed")]["reason"])

    def test_the_same_folder_is_never_compared_with_itself(self):
        self.install()
        code, report = self.run_doctor("--agents-installed-root", str(self.agents),
                                       "--agents-source-root", str(self.agents))
        self.assertEqual(code, 2)
        self.assertFalse(report["integrity_verified"])

    def test_agents_are_never_derived_from_the_skills_roots(self):
        sibling = self.base / "agents"
        sibling.mkdir()
        shutil.copyfile(self.agents_source / "pmc-qa.md", sibling / "pmc-qa.md")
        with Recorder() as rec:
            self.run_doctor()
        self.assertEqual(rec.touched([sibling]), [])

    def test_usage_errors(self):
        for args in (["--agents-source-root", str(self.agents)],
                     ["--installed-only", "--agents-installed-root", str(self.agents),
                      "--agents-source-root", str(self.agents_source)]):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                doctor.main(["--installed-root", str(self.installed_skills), *args])
            self.assertEqual(raised.exception.code, 2)


class ValidateAgentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(os.path.realpath(self.tmp.name))
        self.folder = make_agents(self.base / "agents")

    def check(self, name, text, **kw):
        path = self.folder / name
        path.write_text(text, encoding="utf-8")
        return vs.validate_agent(path).errors

    def test_the_repository_agents_are_exactly_the_inventory_and_valid(self):
        self.assertEqual(sorted(p.name for p in (REPO / "agents").iterdir()), sorted(AGENTS))
        results, problem = vs.validate_agents(REPO / "agents")
        self.assertIsNone(problem)
        self.assertEqual([name for name, r in results if r.errors], [])
        self.assertEqual(doctor.AGENT_FILES, AGENTS)

    def test_rules(self):
        cases = {
            "unknown field": agent_text("pmc-qa.md", fields="name: pmc-qa\ndescription: d\nfoo: 1\ntools: Read\n"),
            "field not used by PMC": agent_text("pmc-qa.md", fields="name: pmc-qa\ndescription: d\nhooks: {}\ntools: Read\n"),
            "name differs from file": agent_text("pmc-qa.md", fields="name: pmc-other\ndescription: d\ntools: Read\n"),
            "missing description": agent_text("pmc-qa.md", fields="name: pmc-qa\ntools: Read\n"),
            "allowlist with Agent": agent_text("pmc-qa.md", fields="name: pmc-qa\ndescription: d\ntools: Read, Agent\n"),
            "inherits everything": agent_text("pmc-qa.md", fields="name: pmc-qa\ndescription: d\nmodel: inherit\n"),
            "both lists": agent_text("pmc-qa.md", fields="name: pmc-qa\ndescription: d\ntools: Read\ndisallowedTools: Agent\n"),
            "tools of the wrong type": agent_text("pmc-qa.md", fields="name: pmc-qa\ndescription: d\ntools: 3\n"),
            "empty body": "---\nname: pmc-qa\ndescription: d\ntools: Read\n---\n\n",
            "no frontmatter": "Just text\n",
            "unclosed frontmatter": "---\nname: pmc-qa\n",
            "duplicate keys": "---\nname: pmc-qa\nname: pmc-qa\ndescription: d\ntools: Read\n---\nBody\n",
            "frontmatter not a mapping": "---\n- a\n---\nBody\n",
        }
        for label, text in cases.items():
            with self.subTest(label):
                self.assertTrue(self.check("pmc-qa.md", text), label)
        self.assertEqual(self.check("pmc-qa.md", agent_text("pmc-qa.md")), [])

    def test_accepted_forms(self):
        ok = (agent_text("pmc-qa.md", fields="name: pmc-qa\ndescription: d\ndisallowedTools: Agent\nmodel: inherit\n"),
              agent_text("pmc-qa.md", fields="name: pmc-qa\ndescription: d\ntools:\n  - Read\n  - Grep\n"))
        for text in ok:
            self.assertEqual(self.check("pmc-qa.md", text), [])

    def test_prefix_is_required(self):
        (self.folder / "other.md").write_text(agent_text("other.md"), encoding="utf-8")
        self.assertTrue(vs.validate_agent(self.folder / "other.md").errors)

    def test_file_kinds_size_and_encoding(self):
        (self.folder / "pmc-qa.md").write_bytes(b"\xff\xfe\x00")
        self.assertTrue(vs.validate_agent(self.folder / "pmc-qa.md").errors)
        (self.folder / "pmc-qa.md").write_text("---\nname: pmc-qa\ndescription: d\ntools: Read\n---\n" + "x" * (300 * 1024),
                                               encoding="utf-8")
        self.assertTrue(any("refusing" in e for e in vs.validate_agent(self.folder / "pmc-qa.md").errors))
        (self.folder / "pmc-qa.md").unlink()
        (self.folder / "pmc-qa.md").mkdir()
        self.assertTrue(any("ordinary" in e for e in vs.validate_agent(self.folder / "pmc-qa.md").errors))
        (self.folder / "pmc-qa.md").rmdir()
        self.assertTrue(any("missing" in e for e in vs.validate_agent(self.folder / "pmc-qa.md").errors))

    def test_links_are_rejected_without_reading(self):
        path = self.folder / "pmc-qa.md"
        real = vs.is_link
        with mock.patch.object(vs, "is_link", lambda p: norm(p) == norm(path) or real(p)), Recorder() as rec:
            errors = vs.validate_agent(path).errors
        self.assertTrue(any("link" in e for e in errors))
        self.assertEqual(rec.touched([path]), [])

    def test_the_folder_is_never_listed_and_neighbors_are_not_read(self):
        neighbor = self.folder / "other-agent.md"
        neighbor.write_text("---\nbroken", encoding="utf-8")
        with Recorder() as rec:
            results, problem = vs.validate_agents(self.folder)
        self.assertIsNone(problem)
        self.assertEqual(rec.touched([neighbor]), [])
        self.assertNotIn(norm(self.folder), rec.paths)
        self.assertEqual([name for name, r in results if r.errors], [])

    def test_cli(self):
        def run(*args):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = vs.main(list(args))
            return code, out.getvalue()
        code, text = run("--agents", str(self.folder))
        self.assertEqual(code, 0)
        self.assertIn("Checked 7 agent file(s)", text)
        self.assertIn("Checked 0 skill(s)", text)
        (self.folder / "pmc-qa.md").unlink()
        code, text = run("--agents", str(self.folder))
        self.assertEqual(code, 1)
        self.assertIn("pmc-qa.md: file is missing", text)
        self.assertEqual(run("--agents", str(self.base / "nope"))[0], 2)
        code, text = run(str(REPO / "skills"))  # skills only: no agent line, as before
        self.assertEqual(code, 0)
        self.assertNotIn("agent file(s)", text)


if __name__ == "__main__":
    unittest.main()
