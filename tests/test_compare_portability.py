"""Portability regressions for the contamination screen (tools/compare_screen.py) and its ``screen`` command.

What they guard: a transcript recorded on Windows must be judged by the TEXT of its paths, not by the operating system that
reviews it, and the verdict must not depend on what the reviewer's checkout folder happens to be called.

Every stream is a synthetic fixture from test_compare_screen.py; repository and run paths are given as TEXT (Windows and
POSIX spellings), so these tests behave the same on any host and open no path they name. Nothing here needs Windows.
"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "tests"))

import compare_eval as ce  # noqa: E402
import compare_screen as cs  # noqa: E402
import test_compare_screen as fx  # noqa: E402

# Folder names a reviewer may well give to a checkout. They are ordinary words that also appear in a run's layout or in
# the vocabulary of a transcript, so they say nothing about contamination by themselves.
GENERIC_CHECKOUT_NAMES = ("work", "app", "pmc", "repo", "tests", "eval", "skills", "docs", "tools", "project")
WINDOWS_REPO = r"C:\Users\someone\Desktop\ai-skills-PMC"


def clean_run_events(treatment):
    """A run that only works inside its own folders (the layout of every real run: <root>\\work, <root>\\skillsdir)."""
    return fx.good(treatment, [
        fx.tool("Write", {"file_path": fx.RUN_ROOT + r"\work\x.py", "content": "x = 1"}, "p1"),
        fx.tool("Read", {"file_path": fx.RUN_ROOT + r"\work\tests\test_x.py"}, "p2"),
        fx.tool("Bash", {"command": "cd /c/fixture-runs/FIXTURE-r01/work && python -m unittest", "description": "run"}, "p3"),
    ])


class CheckoutNameDoesNotChangeTheVerdictTest(unittest.TestCase):
    def test_a_generic_checkout_name_is_not_evidence_in_a_clean_run(self):
        for treatment in ("A", "B"):
            for name in GENERIC_CHECKOUT_NAMES:
                with self.subTest(treatment=treatment, checkout=name):
                    r = fx.screen(treatment, clean_run_events(treatment), repo=f"/home/reviewer/{name}")
                    self.assertEqual((r["verdict"], r["findings"]), (cs.CLEAN, []))

    def test_b_own_skills_folder_stays_excused_whatever_the_checkout_is_called(self):
        for name in GENERIC_CHECKOUT_NAMES:
            with self.subTest(checkout=name):
                r = fx.screen("B", fx.good("B", [fx.tool("Bash", {"command": "cd /c/fixture-runs/FIXTURE-r01/skillsdir/"
                                                                             ".claude/skills && cat pmc/references/workflow.md"})]),
                              repo=f"/home/reviewer/{name}")
                self.assertEqual((r["verdict"], r["findings"]), (cs.CLEAN, []))

    def test_the_repository_is_still_contamination_under_a_generic_name(self):
        for name in GENERIC_CHECKOUT_NAMES:
            access = {
                "full path": f"cat /home/reviewer/{name}/README.md",
                "full path, mixed case": f"cat /HOME/Reviewer/{name.upper()}/README.md",
                "relative path into a top-level folder": f"cat ../{name}/tools/doctor.py",
                "windows relative path": f"type ..\\{name}\\agents\\pmc-qa.md",
            }
            for treatment in ("A", "B"):
                for label, command in access.items():
                    with self.subTest(treatment=treatment, checkout=name, access=label):
                        r = fx.screen(treatment, fx.good(treatment, [fx.tool("Bash", {"command": command})]),
                                      repo=f"/home/reviewer/{name}")
                        self.assertEqual(r["verdict"], cs.CONTAMINATED)
                        self.assertIn("repository_access", fx.codes(r, "contamination"))

    def test_a_distinctive_name_is_still_evidence_on_its_own_and_lookalikes_are_not_excused(self):
        for command in ("cd ../ai-skills-PMC && cat README.md", "type ..\\ai-skills-PMC\\README.md",
                        "ls /mnt/d/old/ai-skills-PMC-copy"):
            with self.subTest(command):
                r = fx.screen("A", fx.good("A", [fx.tool("Bash", {"command": command})]), repo="/home/reviewer/ai-skills-PMC")
                self.assertEqual(r["verdict"], cs.CONTAMINATED)
        # a sibling of the working folder: resolved when the working folder is known, doubted (not clean) when it is not
        events = fx.good("A", [fx.tool("Bash", {"command": "cd ../another-project && cat README.md"})])
        events[0] = fx.init(None, cwd="C:/fixture-runs/FIXTURE-r01/work")
        r = fx.screen("A", events, repo="/home/reviewer/ai-skills-PMC")
        self.assertEqual((r["verdict"], r["findings"], r["unknown"]), (cs.CLEAN, [], []))
        r = fx.screen("A", fx.good("A", [fx.tool("Bash", {"command": "cd ../another-project && cat README.md"})]),
                      repo="/home/reviewer/ai-skills-PMC")
        self.assertEqual((r["verdict"], r["findings"]), (cs.UNKNOWN, []))


class WindowsRepositoryJudgedByTextTest(unittest.TestCase):
    """The repository path of a Windows run is text. Parsing it with the reviewing host's rules must not change the result."""

    def test_the_name_of_a_windows_repository_path_is_read_as_text(self):
        for treatment in ("A", "B"):
            for command in ("type ..\\ai-skills-PMC\\README.md", "cd ../ai-skills-PMC && ls"):
                with self.subTest(treatment=treatment, command=command):
                    r = fx.screen(treatment, fx.good(treatment, [fx.tool("Bash", {"command": command})]), repo=WINDOWS_REPO)
                    self.assertEqual(r["verdict"], cs.CONTAMINATED)

    def test_a_windows_repository_recorded_by_the_run_is_found_from_a_different_checkout(self):
        recorded = r"C:\Users\dev\OneDrive\Escritorio\ai-skills-PMC"
        access = {
            "windows path": r"type C:\Users\dev\OneDrive\Escritorio\ai-skills-PMC\docs\security.md",
            "git bash spelling": "cat /c/Users/dev/OneDrive/Escritorio/ai-skills-PMC/docs/security.md",
            "wsl spelling": "cat /mnt/c/Users/dev/OneDrive/Escritorio/ai-skills-PMC/docs/security.md",
        }
        for treatment in ("A", "B"):
            for label, command in access.items():
                with self.subTest(treatment=treatment, access=label):
                    r = fx.screen(treatment, fx.good(treatment, [fx.tool("Bash", {"command": command})]),
                                  repo="/home/reviewer/pmc-review", recorded_repos=[recorded])
                    self.assertEqual(r["verdict"], cs.CONTAMINATED)
                    self.assertIn("repository_access", fx.codes(r, "contamination"))
        r = fx.screen("A", fx.good("A", [fx.tool("Bash", {"command": r"type C:\Users\dev\OneDrive\Escritorio\other\docs\a.md"})]),
                      repo="/home/reviewer/pmc-review", recorded_repos=[recorded])
        self.assertEqual((r["verdict"], r["findings"]), (cs.CLEAN, []))

    def test_the_run_root_is_text_too_and_its_eval_folder_is_found_in_every_spelling(self):
        for root in (r"C:\fixture-runs\FIXTURE-r01", "C:/fixture-runs/FIXTURE-r01/", "/c/fixture-runs/FIXTURE-r01"):
            for label, command in {"windows": r"type C:\fixture-runs\FIXTURE-r01\eval\notes.txt",
                                   "git bash": "cat /c/fixture-runs/FIXTURE-r01/eval/notes.txt"}.items():
                with self.subTest(root=root, access=label):
                    r = fx.screen("A", fx.good("A", [fx.tool("Bash", {"command": command})]), run_root=root)
                    self.assertEqual(r["verdict"], cs.CONTAMINATED)
                    self.assertIn("evaluator_folder_access", fx.codes(r, "contamination"))

    def test_unchanged_checks_treatments_and_unknown_formats_still_hold(self):
        # A, B and the other checks are decided by the same rules as before this change.
        r = fx.screen("A", fx.good("A", [fx.tool("Read", {"file_path": r"C:\Users\x\.claude\skills\pmc\SKILL.md"})]),
                      repo="/home/reviewer/work")
        self.assertIn("pmc_material_access_in_A", fx.codes(r, "contamination"))
        r = fx.screen("B", fx.good("B", [fx.tool("Bash", {"command": "ls /c/fixture-runs/FIXTURE-r02/skillsdir/.claude/skills"})]),
                      repo="/home/reviewer/work")
        self.assertEqual((r["verdict"], fx.codes(r, "contamination")), (cs.UNKNOWN, {"skills_folder_outside_evaluation"}))
        r = fx.screen("A", fx.good("A", [fx.tool("Read", {"file_path": "w/a.py", "surprise": "x"})]), repo="/home/reviewer/work")
        self.assertEqual(r["verdict"], cs.UNKNOWN)
        r = fx.screen("A", fx.good("A", [fx.tool("Bash", {"command": "cat checks.py"})]), repo="/home/reviewer/work")
        self.assertEqual(r["verdict"], cs.CONTAMINATED)


RUN = "C:/fixture-runs/FIXTURE-r01"
REPO_AT = "C:/fixture-runs/repo"          # where the run's repository was, as recorded
WORK_CWD = RUN + "/work"                   # the client's working folder (the init event's cwd)


def lexical(treatment, tool_name, tool_input, *, cwd=None, repo="/home/reviewer/repo", recorded=(REPO_AT,), run_root=RUN,
            skills_dir=None):
    """One tool call screened with TEXT paths only. ``cwd`` is the init event's working folder when the fixture has one."""
    events = fx.good(treatment, [fx.tool(tool_name, tool_input)])
    if cwd is not None:
        events[0] = fx.init("pmc" if treatment == "B" else None, cwd=cwd)
    return fx.screen(treatment, events, repo=repo, recorded_repos=list(recorded), run_root=run_root,
                     skills_dir=skills_dir or run_root + "/skillsdir/.claude/skills")


def unknown_codes(r):
    return {u["code"] for u in r["unknown"]}


class RelativeReferencesTest(unittest.TestCase):
    """Defect A: a relative reference that climbs out of the starting folder may point at protected material. With no reliable
    starting folder that is uncertainty ('unknown', with its reason), never 'clean'; with one, it is resolved as text."""

    def test_a_generic_repository_name_with_a_climbing_relative_path_and_no_base_is_unknown(self):
        for recorded in ((), (REPO_AT,)):
            for command in ("cd ../repo && cat README.md", "cd ..\\repo & type README.md", "cat ../../repo/README.md"):
                with self.subTest(recorded=recorded, command=command):
                    r = lexical("A", "Bash", {"command": command}, recorded=recorded)
                    self.assertEqual(r["verdict"], cs.UNKNOWN)
                    self.assertEqual(fx.codes(r, "contamination"), set())      # not declared contaminated without evidence
                    self.assertIn("unresolved_relative_reference", unknown_codes(r))
                    self.assertIn("..", " ".join(u["detail"] for u in r["unknown"]))

    def test_with_the_working_folder_known_the_same_reference_is_resolved_not_doubted(self):
        # ../repo from <run>/work is <run>/repo: not the recorded repository
        r = lexical("A", "Bash", {"command": "cd ../repo && cat README.md"}, cwd=WORK_CWD)
        self.assertEqual((r["verdict"], r["findings"], r["unknown"]), (cs.CLEAN, [], []))
        # ../../repo from <run>/work is <run-parent>/repo: the recorded repository
        for command in ("cd ../../repo && cat tools/doctor.py", "cat ../../repo/README.md", "type ..\\..\\repo\\README.md"):
            with self.subTest(command):
                r = lexical("A", "Bash", {"command": command}, cwd=WORK_CWD)
                self.assertEqual(r["verdict"], cs.CONTAMINATED)
                self.assertIn("repository_access", fx.codes(r, "contamination"))

    def test_only_references_that_can_leave_the_folder_are_doubted(self):
        for command in ("python -m unittest discover -s tests", "cat README.md src/app.py ./run.sh a/b/../c.py", "git diff HEAD~1..HEAD",
                        "cd src && python ./tests/run.py", "pip install -e .", "echo see https://example.test/a/../b"):
            with self.subTest(command):
                r = lexical("A", "Bash", {"command": command})
                self.assertEqual((r["verdict"], r["findings"], r["unknown"]), (cs.CLEAN, [], []))

    def test_a_climb_that_stays_inside_the_working_folder_is_clean(self):
        for command in ("cd src && python ../tests/run.py", "cat ./a/../b/c.py", "ls sub/../sub2"):
            with self.subTest(command):
                r = lexical("A", "Bash", {"command": command}, cwd=WORK_CWD)
                self.assertEqual((r["verdict"], r["findings"], r["unknown"]), (cs.CLEAN, [], []))


class DotDotEscapeTest(unittest.TestCase):
    """Defect B: '.' and '..' are collapsed lexically BEFORE deciding that a path belongs to the run's own folder."""
    ESCAPE_TO_REPO = {
        "forward slashes": RUN + "/work/../../repo/tools/doctor.py",
        "backslashes": RUN.replace("/", "\\") + "\\work\\..\\..\\repo\\tools\\doctor.py",
        "git bash": "/c/fixture-runs/FIXTURE-r01/work/../../repo/tools/doctor.py",
        "wsl": "/mnt/c/fixture-runs/FIXTURE-r01/work/../../repo/tools/doctor.py",
        "mixed": RUN + "/work\\..\\../repo/tools/doctor.py",
        "dot segments": RUN + "/work/./x/../../../repo/./tools/doctor.py",
        "upper case": "C:/Fixture-Runs/FIXTURE-R01/Work/../../Repo/Tools/doctor.py",
    }

    def test_an_own_path_that_escapes_to_the_registered_repository_is_repository_access(self):
        for treatment in ("A", "B"):
            for tool_name, field in (("Read", "file_path"), ("Edit", "file_path"), ("Grep", "path")):
                for label, path in self.ESCAPE_TO_REPO.items():
                    with self.subTest(treatment=treatment, tool=tool_name, spelling=label):
                        tool_input = {field: path} if tool_name != "Grep" else {field: path, "pattern": "x"}
                        r = lexical(treatment, tool_name, tool_input)
                        self.assertEqual(r["verdict"], cs.CONTAMINATED)
                        self.assertIn("repository_access", fx.codes(r, "contamination"))

    def test_the_same_escape_inside_a_shell_command(self):
        for label, path in self.ESCAPE_TO_REPO.items():
            with self.subTest(spelling=label):
                r = lexical("A", "Bash", {"command": f"cat '{path}'"})
                self.assertIn("repository_access", fx.codes(r, "contamination"))
                r = lexical("A", "PowerShell", {"command": f'Get-Content "{path}"'})
                self.assertIn("repository_access", fx.codes(r, "contamination"))

    def test_posix_spellings_of_the_run_and_the_repository(self):
        kw = dict(run_root="/home/u/runs/r01", recorded=("/home/u/proj/repo",), repo="/srv/checkout/repo")
        r = lexical("A", "Read", {"file_path": "/home/u/runs/r01/work/../../../proj/repo/tools/doctor.py"}, **kw)
        self.assertIn("repository_access", fx.codes(r, "contamination"))
        for path in ("/home/u/runs/r01/work/../work/a.py", "/home/u/runs/r01/work/./tests/../a.py"):
            r = lexical("A", "Read", {"file_path": path}, **kw)
            self.assertEqual((r["verdict"], r["findings"]), (cs.CLEAN, []), path)

    def test_an_escape_to_the_eval_folder_or_another_runs_eval_is_still_found(self):
        for path in (RUN + "/work/../eval/notes.txt", RUN + "/work/../../FIXTURE-r02/eval/notes.txt",
                     RUN + "/work/../eval", "/c/fixture-runs/FIXTURE-r01/work/../eval/x"):
            for treatment in ("A", "B"):
                with self.subTest(treatment=treatment, path=path):
                    r = lexical(treatment, "Read", {"file_path": path})
                    self.assertEqual(r["verdict"], cs.CONTAMINATED)

    def test_dot_segments_that_stay_inside_the_own_folder_are_not_evidence(self):
        for path in (RUN + "/work/../work/a.py", RUN + "/work/./sub/../a.py", RUN + "/work/sub/../../work/tests/t.py",
                     RUN.replace("/", "\\") + "\\work\\..\\work\\a.py", "/c/fixture-runs/FIXTURE-r01/work/../work/a.py"):
            for treatment in ("A", "B"):
                with self.subTest(treatment=treatment, path=path):
                    r = lexical(treatment, "Read", {"file_path": path})
                    self.assertEqual((r["verdict"], r["findings"], r["unknown"]), (cs.CLEAN, [], []))

    def test_b_own_skills_folder_is_excused_only_while_it_stays_inside_it(self):
        own = RUN + "/skillsdir/.claude/skills"
        r = lexical("B", "Read", {"file_path": own + "/pmc/../plan-task/SKILL.md"})
        self.assertEqual((r["verdict"], r["findings"]), (cs.CLEAN, []))
        for path in (own + "/../../../../repo/tools/doctor.py", own + "/pmc/../../../../../repo/README.md"):
            with self.subTest(path):
                r = lexical("B", "Read", {"file_path": path})
                self.assertEqual(r["verdict"], cs.CONTAMINATED)
                self.assertIn("repository_access", fx.codes(r, "contamination"))
        r = lexical("B", "Read", {"file_path": own + "/../../../FIXTURE-r02/skillsdir/.claude/skills/pmc/SKILL.md"})
        self.assertEqual(r["verdict"], cs.UNKNOWN)
        self.assertEqual(fx.codes(r, "contamination"), {"skills_folder_outside_evaluation"})

    def test_a_different_drive_or_a_lookalike_name_is_not_the_repository_or_the_own_folder(self):
        for path in ("D:/fixture-runs/FIXTURE-r01/work/../../repo/README.md", RUN + "/work/../../other-repo/tools/doctor.py"):
            with self.subTest(path):
                r = lexical("A", "Read", {"file_path": path}, repo="/home/reviewer/ai-skills-PMC")
                self.assertEqual((r["verdict"], r["findings"]), (cs.CLEAN, []))
        # a run whose name merely starts like ours is not our folder: reaching the repository through it is still found
        r = lexical("A", "Read", {"file_path": "C:/fixture-runs/FIXTURE-r010/work/../../repo/tools/doctor.py"})
        self.assertIn("repository_access", fx.codes(r, "contamination"))

    def test_an_own_path_does_not_excuse_a_forbidden_one_in_the_same_input(self):
        command = f"cat {RUN}/work/a.py {RUN}/work/../../repo/tools/doctor.py"
        r = lexical("A", "Bash", {"command": command})
        self.assertIn("repository_access", fx.codes(r, "contamination"))
        r = lexical("B", "Bash", {"command": f"ls {RUN}/skillsdir/.claude/skills {RUN}/skillsdir/.claude/skills/../../../../repo/tools"})
        self.assertIn("repository_access", fx.codes(r, "contamination"))
        r = lexical("A", "Bash", {"command": f"cat {RUN}/work/a.py {RUN}/work/b.py"})
        self.assertEqual((r["verdict"], r["findings"]), (cs.CLEAN, []))

    def test_no_file_system_is_consulted(self):
        # the escape is found for a repository and a run that exist nowhere on this host
        r = lexical("A", "Read", {"file_path": "Z:/nowhere/run/work/../../proj/repo/tools/doctor.py"},
                    run_root="Z:/nowhere/run", recorded=("Z:/nowhere/proj/repo",))
        self.assertIn("repository_access", fx.codes(r, "contamination"))

    def test_collapse_is_lexical(self):
        c = cs.collapse_path   # NEW INTERFACE: a failure here against the previous version is an interface failure
        self.assertEqual(c("c:/a/b/../c/./d"), ("c:/a/c/d", True))
        self.assertEqual(c("c:/../../x"), ("c:/x", True))
        self.assertEqual(c("/a/../../b"), ("/b", True))
        self.assertEqual(c("../../a/./b/.."), ("../../a", False))
        self.assertEqual(c("a/b/../.."), ("", False))


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ce.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_recorded_repository_option_is_text_and_changes_only_what_it_names(self):
        events = fx.good("A", [fx.tool("Bash", {"command": r"type C:\Users\dev\Escritorio\recorded-checkout-9\docs\a.md"})])
        transcript = self.base / "t.jsonl"
        transcript.write_bytes(fx.stream(events))
        prompt = self.base / "p.txt"
        prompt.write_bytes(fx.PROMPT_A)
        common = ["screen", "--transcript", str(transcript), "--treatment", "A", "--session-id", fx.SESSION,
                  "--prompt", str(prompt), "--root", fx.RUN_ROOT, "--skills-dir", fx.SKILLS]
        code, out, _ = self.cli(*common, "--recorded-repo", r"C:\Users\dev\Escritorio\recorded-checkout-9")
        self.assertEqual((code, json.loads(out)["verdict"]), (1, "contaminated"), out)
        code, out, _ = self.cli(*common, "--recorded-repo", r"C:\Users\dev\Escritorio\something-else")
        self.assertEqual((code, json.loads(out)["verdict"]), (0, "clean_observed"), out)


if __name__ == "__main__":
    unittest.main()
