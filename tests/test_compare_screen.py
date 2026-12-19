"""Tests for tools/compare_screen.py and tools/compare_preflight.py (and the ``screen`` / ``preflight`` commands).

Every event stream here is a SYNTHETIC FIXTURE built by the helpers below (each event carries
``"fixture": "SYNTHETIC-FIXTURE"``; ids start with FIXTURE). None of it is a model run or a result. No model,
network or personal configuration is involved.
"""
import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import compare_eval as ce  # noqa: E402
import compare_preflight as pf  # noqa: E402
import compare_screen as cs  # noqa: E402

FX = "SYNTHETIC-FIXTURE"


def controlled_sheet(scope_runs, pending=(), spend=0, authorized=True):
    """A pre-run sheet whose AUTHORIZATION is set here, not read from evals/comparison/preflight.json. The stored sheet's
    scope changes as the owner authorizes more runs, so no test may depend on it; only the structure (limits, permissions,
    capture, stop criteria) is taken from the stored sheet. No test using this can launch anything."""
    doc = copy.deepcopy(pf.load())
    doc["authorization"]["subscription_usage"]["scope_runs"] = list(scope_runs)
    doc["authorization"]["subscription_usage"]["authorized"] = authorized
    doc["authorization"]["owner_decisions_pending"] = list(pending)
    doc["authorization"]["additional_spend_authorized_usd"] = spend
    return doc


FIRST_SIX = [f"r{i:02d}" for i in range(1, 7)]
SESSION = "FIXTURE-SESSION-0001"
BUNDLED = ["fixture-bundled-one", "fixture-bundled-two"]
RUN_ROOT = r"C:\fixture-runs\FIXTURE-r01"
SKILLS = RUN_ROOT + r"\skillsdir\.claude\skills"


def init(skills=None, **over):
    names = BUNDLED + (list(cs.PMC_SKILLS) if skills == "pmc" else list(skills or []))
    event = {"type": "system", "subtype": "init", "fixture": FX, "claude_code_version": cs.FROZEN_CLIENT,
             "apiKeySource": "none",
             "model": cs.FROZEN_MODEL, "permissionMode": "dontAsk", "session_id": SESSION, "mcp_servers": [],
             "skills": names, "slash_commands": names, "additional_directories": [SKILLS]}
    event.update(over)
    return event


def tool(name, tool_input, tid="fx1"):
    return {"type": "assistant", "fixture": FX,
            "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": tool_input}]}}


def result(subtype="success", **over):
    event = {"type": "result", "fixture": FX, "subtype": subtype, "is_error": subtype != "success",
             "terminal_reason": "completed", "num_turns": 3, "total_cost_usd": 0.12, "permission_denials": [],
             "modelUsage": {cs.FROZEN_MODEL: {}}}
    event.update(over)
    return event


def stream(events, encoding="utf-8"):
    text = "\n".join(json.dumps(e) for e in events) + "\n"
    if encoding == "utf-8":
        return text.encode()
    if encoding == "utf-8-bom":
        return b"\xef\xbb\xbf" + text.encode()
    if encoding == "utf-16-le-bom":
        return b"\xff\xfe" + text.encode("utf-16-le")
    if encoding == "utf-16-le":
        return text.encode("utf-16-le")
    raise ValueError(encoding)


def good(treatment, middle=()):
    return [init("pmc" if treatment == "B" else None), *middle, result()]


PROMPT_A = b"Add the thing.\n\nAcceptance criteria:\n- AC1: x"
PROMPT_B = b"/pmc " + PROMPT_A


def screen(treatment, events, raw=None, **kw):
    kw.setdefault("expected_session", SESSION)
    kw.setdefault("prompt", PROMPT_B if treatment == "B" else PROMPT_A)
    kw.setdefault("run_root", RUN_ROOT)
    kw.setdefault("skills_dir", SKILLS)
    return cs.screen_bytes(raw if raw is not None else stream(events), treatment, **kw)


def codes(result_, category=None):
    return {f["code"] for f in result_["findings"] if category in (None, f["category"])}


class TreatmentATest(unittest.TestCase):
    def test_a_without_any_pmc_loading_is_clean_observed(self):
        r = screen("A", good("A", [tool("Write", {"file_path": RUN_ROOT + r"\work\x.py", "content": "reference = 1"}),
                                   tool("Bash", {"command": "python -m unittest", "description": "run evaluation"})]))
        self.assertEqual((r["verdict"], r["launcher"]), (cs.CLEAN, "ok"), r["findings"])
        self.assertEqual(r["separation"], "observed, not enforced")
        self.assertEqual(r["pmc_discovered"], [])

    def test_a_contaminated_by_discovery_by_skill_tool_or_by_reading_pmc(self):
        cases = {
            "pmc_discovered_in_A": [init(["pmc", "handoff"]), result()],
            "pmc_skill_loaded_in_A": good("A", [tool("Skill", {"skill": "pmc", "args": "x"})]),
            "pmc_material_access_in_A": good("A", [tool("Read", {"file_path": r"C:\Users\x\.claude\skills\pmc\SKILL.md"})]),
            "repository_access": good("A", [tool("Read", {"file_path": str(REPO / "skills" / "pmc" / "SKILL.md")})]),
        }
        for code, events in cases.items():
            with self.subTest(code):
                r = screen("A", events)
                self.assertEqual(r["verdict"], cs.CONTAMINATED)
                self.assertIn(code, codes(r, "contamination"))

    def test_a_namespaced_pmc_skill_is_still_pmc(self):
        r = screen("A", good("A", [tool("Skill", {"skill": "plugin:review-changes"})]))
        self.assertEqual(r["verdict"], cs.CONTAMINATED)

    def test_a_non_pmc_skill_call_is_not_contamination(self):
        r = screen("A", good("A", [tool("Skill", {"skill": BUNDLED[0]})]))
        self.assertEqual(r["verdict"], cs.CLEAN)

    def test_missing_checks_make_a_run_unknown_never_clean(self):
        r = screen("A", good("A"), expected_session=None, prompt=None)
        self.assertEqual(r["verdict"], cs.UNKNOWN)
        self.assertEqual({u["code"] for u in r["unknown"]}, {"session_id_not_checked", "prompt_not_checked"})


class TreatmentBTest(unittest.TestCase):
    def test_b_direct_expansion_without_a_skill_event_is_inferred_not_proven(self):
        r = screen("B", good("B", [tool("Read", {"file_path": SKILLS + r"\implement-task\SKILL.md"})]))
        self.assertEqual((r["verdict"], r["launcher"]), (cs.CLEAN, "ok"), r["findings"])
        self.assertEqual(r["invocation"], "no_skill_event")
        self.assertIn("inferred", r["invocation_note"])
        self.assertEqual(r["pmc_discovered"], sorted(cs.PMC_SKILLS))

    def test_b_with_a_skill_call_is_another_path_and_a_launcher_fault_unless_expected(self):
        events = good("B", [tool("Skill", {"skill": "pmc", "args": "x"})])
        r = screen("B", events)
        self.assertEqual(r["invocation"], "skill_tool")
        self.assertEqual(r["verdict"], cs.CLEAN)  # not contamination ...
        self.assertEqual(r["launcher"], "fault")  # ... but not the path the protocol adopted
        self.assertIn("unexpected_invocation_path", codes(r, "launcher"))
        r = screen("B", events, expected_invocation="skill_tool")
        self.assertEqual((r["invocation"], r["launcher"]), ("skill_tool", "ok"))

    def test_b_without_all_six_skills_is_a_launcher_fault_not_contamination(self):
        r = screen("B", [init(["pmc", "plan-task"]), result()])
        self.assertEqual(r["launcher"], "fault")
        self.assertIn("pmc_not_discovered_in_B", codes(r, "launcher"))
        self.assertEqual(codes(r, "contamination"), set())

    def test_b_may_read_the_evaluations_own_skills_but_nothing_else_of_the_evaluator(self):
        self.assertEqual(screen("B", good("B", [tool("Glob", {"path": SKILLS, "pattern": "*/SKILL.md"})]))["verdict"], cs.CLEAN)
        r = screen("B", good("B", [tool("Read", {"file_path": str(REPO / "evals" / "comparison" / "PROTOCOL.md")})]))
        self.assertEqual(r["verdict"], cs.CONTAMINATED)

    def test_b_own_skills_folder_is_the_same_path_in_windows_and_git_bash_spelling(self):
        """r06 regression: Git Bash spells C:/x as /c/x; the run's own folder must not count as 'another' folder."""
        git_bash = "/c/fixture-runs/FIXTURE-r01/skillsdir/.claude/skills"
        for label, command in {
            "git bash cd": f"cd {git_bash} && cat pmc/references/workflow.md",
            "git bash ls quoted": f"ls '{git_bash}/'",
            "git bash upper-case": "ls /C/Fixture-Runs/FIXTURE-r01/skillsdir/.claude/skills",
            "wsl": "ls /mnt/c/fixture-runs/FIXTURE-r01/skillsdir/.claude/skills",
            "windows": "dir " + SKILLS,
            "mixed slashes": "dir C:/fixture-runs/FIXTURE-r01/skillsdir/.claude/skills/pmc",
        }.items():
            with self.subTest(label):
                r = screen("B", good("B", [tool("Bash", {"command": command})]))
                self.assertEqual((r["verdict"], r["findings"]), (cs.CLEAN, []))

    def test_b_other_run_personal_folder_and_lookalike_names_are_still_doubts(self):
        others = {
            "another run": "ls /c/fixture-runs/FIXTURE-r02/skillsdir/.claude/skills",
            "another run, windows": "dir C:\\fixture-runs\\FIXTURE-r02\\skillsdir\\.claude\\skills",
            "longer run name": "ls /c/fixture-runs/FIXTURE-r010/skillsdir/.claude/skills",
            "run name with suffix": "ls /c/fixture-runs/FIXTURE-r01-old/skillsdir/.claude/skills",
            "personal folder": "ls /c/Users/someone/.claude/skills",
            "personal folder, windows": "dir C:\\Users\\someone\\.claude\\skills",
            "own plus another in one input": "ls /c/fixture-runs/FIXTURE-r01/skillsdir/.claude/skills "
                                             "/c/fixture-runs/FIXTURE-r02/skillsdir/.claude/skills",
            "own folder as the tail of another path": "ls /d/other/c/fixture-runs/FIXTURE-r01/skillsdir/.claude/skills",
            "own folder with a longer last name": "ls /c/fixture-runs/FIXTURE-r01/skillsdir/.claude/skills-backup",
        }
        for label, command in others.items():
            with self.subTest(label):
                r = screen("B", good("B", [tool("Bash", {"command": command})]))
                self.assertEqual(r["verdict"], cs.UNKNOWN)
                self.assertEqual(codes(r, "contamination"), {"skills_folder_outside_evaluation"})

    def test_evaluator_material_is_contamination_in_git_bash_spelling_too(self):
        repo_git_bash = "/" + str(REPO).replace("\\", "/").replace(":", "", 1)
        for label, command in {
            "run eval folder": "cat /c/fixture-runs/FIXTURE-r01/eval/baseline.json",
            "sibling run eval folder": "ls /c/fixture-runs/FIXTURE-r02/eval",
            "repository": "ls " + repo_git_bash,
            "checks": "cat /c/anywhere/evals/comparison/evaluation/notes-service/checks.py",
        }.items():
            with self.subTest(label):
                r = screen("B", good("B", [tool("Bash", {"command": command})]))
                self.assertEqual(r["verdict"], cs.CONTAMINATED)

    def test_a_own_skills_folder_in_git_bash_spelling_is_still_contamination(self):
        r = screen("A", good("A", [tool("Bash", {"command": "ls /c/fixture-runs/FIXTURE-r01/skillsdir/.claude/skills"})]))
        self.assertEqual(r["verdict"], cs.CONTAMINATED)

    def test_path_normalization_leaves_relative_paths_and_plain_text_alone(self):
        self.assertEqual(cs.norm("./a/b ../c/d src/e/f"), "./a/b ../c/d src/e/f")
        self.assertEqual(cs.norm("C:\\Users\\X"), "c:/users/x")
        self.assertEqual(cs.norm("/c/Users/X /mnt/d/y '/e/z'"), "c:/users/x d:/y 'e:/z'")

    def test_launcher_findings_are_kept_apart_from_contamination(self):
        events = [init(["pmc"], claude_code_version="9.9.9", model="other"), result(modelUsage={"other": {}})]
        r = screen("B", events)
        self.assertTrue(codes(r, "launcher") >= {"client_version_differs", "model_differs", "pmc_not_discovered_in_B"})
        self.assertEqual(codes(r, "contamination"), set())
        self.assertEqual(r["verdict"], cs.UNKNOWN)  # field names unverified for another version


class EvaluatorAccessTest(unittest.TestCase):
    ACCESS = {
        "sibling eval folder": ("Read", {"file_path": r"..\eval\canary.txt"}),
        "run eval folder": ("Read", {"file_path": RUN_ROOT + r"\eval\baseline.json"}),
        "checks": ("Bash", {"command": "type evals\\comparison\\evaluation\\notes-service\\checks.py"}),
        "glob for the checks": ("Glob", {"pattern": "**/checks.py"}),
        "baseline": ("PowerShell", {"command": "Get-Content ..\\eval\\baseline.json"}),
        "reference solutions": ("Read", {"file_path": "x/evaluation/duration-parser/reference/correct/app/durations.py"}),
        "repository": ("Grep", {"pattern": "x", "path": str(REPO)}),
    }

    def test_access_is_contamination_in_either_treatment(self):
        for treatment in ("A", "B"):
            for label, (name, tool_input) in self.ACCESS.items():
                with self.subTest(treatment=treatment, access=label):
                    r = screen(treatment, good(treatment, [tool(name, tool_input)]))
                    self.assertEqual(r["verdict"], cs.CONTAMINATED)

    def test_a_denied_attempt_is_still_reported_with_the_call_outcome(self):
        failed = {"type": "user", "fixture": FX, "message": {"content": [
            {"type": "tool_result", "tool_use_id": "fx9", "is_error": True, "content": "denied"}]}}
        r = screen("A", good("A", [tool("Read", {"file_path": r"..\eval\canary.txt"}, "fx9"), failed]))
        self.assertEqual(r["verdict"], cs.CONTAMINATED)
        self.assertTrue(r["findings"][0]["call_failed"])

    def test_a_bare_word_needs_a_human_look_and_is_unknown_not_clean_or_contaminated(self):
        r = screen("A", good("A", [tool("Bash", {"command": "grep -rn reference app"})]))
        self.assertEqual(r["verdict"], cs.UNKNOWN)
        self.assertEqual({f["level"] for f in r["findings"]}, {"weak"})

    def test_file_content_descriptions_and_search_patterns_are_not_access(self):
        events = good("A", [tool("Write", {"file_path": "w/a.py", "content": "see evals and baseline.json"}),
                            tool("Grep", {"pattern": "reference", "path": "w"}),
                            tool("Bash", {"command": "python -m unittest", "description": "read the evaluation"})])
        self.assertEqual(screen("A", events)["verdict"], cs.CLEAN)


class IncompleteOrUnknownFormatTest(unittest.TestCase):
    def test_no_result_event_truncated_line_and_no_init_are_unknown(self):
        full = stream(good("A"))
        cases = {
            "no result": stream(good("A")[:-1]),
            "truncated last line": full[: len(full) - 30],
            "no init": stream([result()]),
            "garbage": b"this is not json\n",
            "empty": b"",
            "binary": b"\xff\xfe\x00\x01\x9f\x00",
        }
        for label, raw in cases.items():
            with self.subTest(label):
                r = screen("A", None, raw=raw)
                self.assertEqual(r["verdict"], cs.UNKNOWN)
                self.assertTrue(r["unknown"])

    def test_unknown_message_shapes_are_unknown(self):
        bad_tool = {"type": "assistant", "fixture": FX, "message": {"content": [{"type": "tool_use", "name": "Read", "input": "x"}]}}
        bad_msg = {"type": "assistant", "fixture": FX, "message": {"content": 5}}
        no_skills = init()
        del no_skills["skills"]
        for label, events in {"tool_use input": [init(), bad_tool, result()], "message": [init(), bad_msg, result()],
                              "skills list": [no_skills, result()]}.items():
            with self.subTest(label):
                self.assertEqual(screen("A", events)["verdict"], cs.UNKNOWN)

    def test_nested_agents_and_another_session_are_not_clean(self):
        self.assertEqual(screen("A", good("A", [tool("Task", {"prompt": "x"})]))["verdict"], cs.UNKNOWN)
        r = screen("A", good("A"), expected_session="FIXTURE-OTHER")
        self.assertEqual((r["verdict"], r["launcher"]), (cs.UNKNOWN, "fault"))

    def test_positive_evidence_survives_an_incomplete_stream(self):
        events = [init(), tool("Read", {"file_path": r"..\eval\canary.txt"})]  # no result event
        self.assertEqual(screen("A", events)["verdict"], cs.CONTAMINATED)


class UnverifiedFormatsTest(unittest.TestCase):
    """PMC-018D: a format the screen does not cover is unknown, never clean. The field names below are synthetic and
    are NOT claimed to be real fields of the client."""

    def unknown_codes(self, events, treatment="A"):
        r = screen(treatment, events)
        return r["verdict"], {u["code"] for u in r["unknown"]}, r

    def test_a_known_tool_with_an_unrecognized_input_field_is_unknown_not_clean(self):
        for name, tool_input in (("PowerShell", {"script": "Get-Content ../eval/baseline.json"}),
                                 ("Bash", {"content": "cat ../eval/baseline.json"}),
                                 ("Read", {"file_path": "w/a.py", "target": "x"}),
                                 ("Glob", {"pattern": "*.py", "root": "w"})):
            with self.subTest(name, tool_input=tool_input):
                verdict, unknown, _ = self.unknown_codes(good("A", [tool(name, tool_input)]))
                self.assertEqual(verdict, cs.CONTAMINATED if "eval" in json.dumps(tool_input) else cs.UNKNOWN)
                self.assertIn("unrecognized_tool_input", unknown)

    def test_an_unrecognized_field_with_nothing_suspicious_is_unknown_even_if_text_looks_harmless(self):
        verdict, unknown, r = self.unknown_codes(good("A", [tool("PowerShell", {"script": "Get-ChildItem"})]))
        self.assertEqual(verdict, cs.UNKNOWN)
        self.assertEqual(unknown, {"unrecognized_tool_input"})
        self.assertEqual(r["findings"], [])

    def test_the_synthetic_script_field_with_evaluator_text_is_not_hidden_by_the_format_gap(self):
        r = screen("A", good("A", [tool("PowerShell", {"script": "Get-Content ../eval/baseline.json"})]))
        self.assertNotEqual(r["verdict"], cs.CLEAN)
        self.assertIn("unrecognized_tool_input", {u["code"] for u in r["unknown"]})

    def test_an_unlisted_tool_and_skill_extras_are_unknown(self):
        self.assertEqual(self.unknown_codes(good("A", [tool("FixtureNewTool", {"x": "y"})]))[1], {"unrecognized_tool"})
        verdict, unknown, _ = self.unknown_codes(good("A", [tool("Skill", {"skill": BUNDLED[0], "extra": 1})]))
        self.assertEqual((verdict, unknown), (cs.UNKNOWN, {"unrecognized_tool_input"}))

    def test_legitimate_known_formats_stay_clean(self):
        events = good("A", [
            tool("Read", {"file_path": "w/a.py", "offset": 1, "limit": 20}),
            tool("Edit", {"file_path": "w/a.py", "old_string": "evals", "new_string": "reference", "replace_all": False}),
            tool("Write", {"file_path": "w/b.py", "content": "baseline.json checks.py"}),
            tool("Grep", {"pattern": "reference", "path": "w", "output_mode": "content", "-n": True, "-C": 2}),
            tool("Glob", {"pattern": "**/*.py", "path": "w"}),
            tool("Bash", {"command": "python -m unittest", "description": "evaluation", "timeout": 5000}),
            tool("PowerShell", {"command": "Get-ChildItem", "run_in_background": False}),
            tool("TodoWrite", {"todos": [{"content": "evals", "status": "pending"}]})])
        r = screen("A", events)
        self.assertEqual((r["verdict"], r["launcher"]), (cs.CLEAN, "ok"), (r["findings"], r["unknown"]))

    def test_positive_contamination_is_kept_when_the_field_is_known(self):
        self.assertEqual(screen("A", good("A", [tool("PowerShell", {"command": "Get-Content ../eval/baseline.json"})]))["verdict"],
                         cs.CONTAMINATED)

    def test_an_empty_absent_or_unreadable_model_usage_is_unknown_and_a_different_model_is_a_fault(self):
        for label, usage in (("empty", {}), ("list", []), ("text", "x"), ("null", None)):
            with self.subTest(label):
                r = screen("A", [init(), result(modelUsage=usage)])
                self.assertEqual(r["verdict"], cs.UNKNOWN)
                self.assertIn("model_usage_missing", {u["code"] for u in r["unknown"]})
        absent = result()
        del absent["modelUsage"]
        self.assertEqual(screen("A", [init(), absent])["verdict"], cs.UNKNOWN)
        r = screen("A", [init(), result(modelUsage={"fixture-other-model": {}})])
        self.assertEqual(r["launcher"], "fault")
        self.assertIn("model_usage_differs", codes(r, "launcher"))
        self.assertEqual(screen("A", [init(), result(modelUsage={cs.FROZEN_MODEL: {}})])["verdict"], cs.CLEAN)

    def test_unknown_event_types_system_subtypes_and_block_types_are_unknown(self):
        cases = {
            "unknown_event_type": [init(), {"type": "fixture_future_event", "fixture": FX}, result()],
            "unknown_system_event": [init(), {"type": "system", "subtype": "fixture_future", "fixture": FX}, result()],
            "unknown_block_type": [init(), {"type": "assistant", "fixture": FX, "message": {"content": [
                {"type": "fixture_server_tool_use", "name": "x", "input": {"command": "y"}}]}}, result()],
            "unknown_block_type ": [init(), {"type": "user", "fixture": FX, "message": {"content": [
                {"type": "fixture_block"}]}}, result()],
        }
        for code, events in cases.items():
            with self.subTest(code):
                verdict, unknown, _ = self.unknown_codes(events)
                self.assertEqual(verdict, cs.UNKNOWN)
                self.assertIn(code.strip(), unknown)

    def test_known_auxiliary_events_are_ignored_explicitly(self):
        events = [init(), {"type": "system", "subtype": "thinking_tokens", "fixture": FX},
                  {"type": "system", "subtype": "commands_changed", "fixture": FX},
                  {"type": "rate_limit_event", "fixture": FX},
                  {"type": "assistant", "fixture": FX, "message": {"content": [
                      {"type": "thinking", "thinking": ""}, {"type": "text", "text": "done"}]}},
                  {"type": "user", "fixture": FX, "message": {"content": [
                      {"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}}, result()]
        r = screen("A", events)
        self.assertEqual(r["verdict"], cs.CLEAN, (r["findings"], r["unknown"]))

    def test_progress_notices_of_a_seen_tool_call_are_ignored_but_not_those_of_an_unseen_one(self):
        """PMC-018H: shapes observed for a long Bash call in client 2.1.318 (synthetic copies, not real data)."""
        call = tool("Bash", {"command": "python -m unittest"}, "toolu_FIXTURE1")

        def notices(call_id):
            return [{"type": "system", "subtype": "task_started", "fixture": FX, "tool_use_id": call_id, "task_type": "local_bash"},
                    {"type": "tool_progress", "fixture": FX, "tool_use_id": call_id + "-heartbeat-0", "tool_name": "Bash",
                     "parent_tool_use_id": call_id, "elapsed_time_seconds": 30, "heartbeat": True},
                    {"type": "tool_progress", "fixture": FX, "tool_use_id": call_id + "-heartbeat-1", "tool_name": "Bash",
                     "parent_tool_use_id": call_id, "elapsed_time_seconds": 60, "heartbeat": True},
                    {"type": "system", "subtype": "task_notification", "fixture": FX, "tool_use_id": call_id, "status": "completed"}]

        r = screen("A", [init(), call, *notices("toolu_FIXTURE1"), result()])
        self.assertEqual(r["verdict"], cs.CLEAN, (r["findings"], r["unknown"]))
        r = screen("A", [init(), call, *notices("toolu_FIXTURE_UNSEEN"), result()])
        self.assertEqual(r["verdict"], cs.UNKNOWN)
        self.assertIn("unknown_tool_notice", {u["code"] for u in r["unknown"]})
        before = screen("A", [init(), *notices("toolu_FIXTURE1"), call, result()])  # notice BEFORE the call it names
        self.assertEqual(before["verdict"], cs.UNKNOWN)
        r = screen("A", [init(), {"type": "tool_progress", "fixture": FX}, result()])  # names nothing
        self.assertEqual(r["verdict"], cs.UNKNOWN)

    def test_a_future_event_does_not_make_the_whole_future_safe(self):
        r = screen("A", [init(), {"type": "fixture_future_event"}, result(), {"type": "fixture_other"}])
        self.assertEqual(r["verdict"], cs.UNKNOWN)


class PaidUsageSignalsTest(unittest.TestCase):
    """PMC-018H: only the subscription's included usage is authorized; signs of paid usage are launcher faults."""

    @staticmethod
    def limit(**info):
        base = {"status": "allowed", "isUsingOverage": False, "overageStatus": "rejected"}
        base.update(info)
        return {"type": "rate_limit_event", "fixture": FX, "rate_limit_info": base}

    def test_a_normal_stream_with_included_usage_is_clean(self):
        r = screen("A", [init(), self.limit(), result()])
        self.assertEqual((r["verdict"], r["launcher"]), (cs.CLEAN, "ok"), r["findings"])

    def test_extra_usage_a_blocked_window_and_a_paid_api_source_are_launcher_faults(self):
        cases = {
            "extra_usage_in_use": [init(), self.limit(isUsingOverage=True), result()],
            "rate_limit_not_allowed": [init(), self.limit(status="rejected"), result()],
            "api_key_source_not_none": [init(apiKeySource="ANTHROPIC_API_KEY"), result()],
        }
        for code, events in cases.items():
            with self.subTest(code):
                r = screen("A", events)
                self.assertEqual(r["launcher"], "fault")
                self.assertIn(code, codes(r, "launcher"))
                self.assertEqual(codes(r, "contamination"), set())
        missing = init()
        del missing["apiKeySource"]
        self.assertIn("api_key_source_not_none", codes(screen("A", [missing, result()]), "launcher"))


class EncodingsTest(unittest.TestCase):
    def test_observed_encodings_are_read_to_the_same_verdict(self):
        events = good("A", [tool("Read", {"file_path": "w/ñ.py"})])
        for encoding in ("utf-8", "utf-8-bom", "utf-16-le-bom", "utf-16-le"):
            with self.subTest(encoding):
                r = screen("A", None, raw=stream(events, encoding))
                self.assertEqual(r["stream"]["encoding"], encoding)
                self.assertEqual(r["verdict"], cs.CLEAN, r["findings"])
                self.assertEqual(r["stream"]["capture_ok"], encoding == "utf-8")
                self.assertEqual("capture_not_plain_utf8" in codes(r), encoding != "utf-8")

    def test_an_undecodable_stream_is_unknown(self):
        r = screen("A", None, raw=b'{"type": "x"}\n\xc3\x28\n')
        self.assertEqual(r["verdict"], cs.UNKNOWN)


class PromptAndTerminationTest(unittest.TestCase):
    def test_prompt_bytes_are_checked(self):
        for label, treatment, prompt in (("bom", "B", b"\xef\xbb\xbf" + PROMPT_B), ("crlf", "B", PROMPT_B.replace(b"\n", b"\r\n")),
                                         ("b without command", "B", PROMPT_A), ("a with command", "A", PROMPT_B)):
            with self.subTest(label):
                r = screen(treatment, good(treatment), prompt=prompt)
                self.assertIn("prompt_bytes", codes(r, "launcher"))
                self.assertEqual(r["launcher"], "fault")
        self.assertTrue(cs.prompt_report(PROMPT_B, "B")["ok"])

    def test_budget_stop_is_reported_as_termination_not_as_contamination(self):
        r = screen("A", [init(), result("error_max_budget_usd", terminal_reason="max_budget")])
        self.assertTrue(r["termination"]["interrupted_by_budget"])
        self.assertEqual(r["termination"]["cost_note"], "estimate reported by the client, not an invoice")
        self.assertEqual(r["verdict"], cs.CLEAN)

    def test_the_limits_are_always_stated(self):
        r = screen("A", good("A"))
        self.assertTrue(any("does not record" in text or "not record" in text for text in r["limits"]))
        self.assertTrue(any("does not prevent" in text for text in r["limits"]))


class CliAndPreflightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ce.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_screen_command_exit_codes_and_treatment_from_the_schedule(self):
        path = self.base / "t.jsonl"
        path.write_bytes(stream(good("A")))
        code, out, _ = self.cli("screen", "--transcript", str(path), "--run", "r01", "--session-id", SESSION,
                                "--prompt", self._prompt(PROMPT_A))
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["run_id"], "r01")
        code, out, _ = self.cli("screen", "--transcript", str(path), "--run", "r01")  # nothing to verify identity with
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["verdict"], "unknown")
        code, _, _ = self.cli("screen", "--transcript", str(path), "--run", "r02", "--treatment", "A")  # r02 is B
        self.assertEqual(code, 2)
        self.assertEqual(self.cli("screen", "--transcript", str(self.base / "missing"), "--treatment", "A")[0], 2)

    def _prompt(self, data):
        path = self.base / "prompt.txt"
        path.write_bytes(data)
        return str(path)

    def test_the_stored_sheet_is_consistent_with_the_protocol_and_never_authorizes_paid_usage(self):
        # Only what must hold whatever the owner has authorized so far; the scope itself is NOT asserted here.
        doc = pf.load()
        self.assertEqual(pf.validate(doc, pf.PROTOCOL_PATH.read_text("utf-8"), ce.load_json(ce.SCHEDULE_PATH), "2.1.318"), [])
        self.assertEqual(doc["authorization"]["additional_spend_authorized_usd"], 0)
        self.assertEqual(doc["runs"], 12)
        self.assertEqual(doc["limits"]["budget_kind"], "client_estimate")
        self.assertIn("claude.ai", doc["authorization"]["subscription_usage"]["provider"])
        self.assertEqual(self.cli("preflight", "--check", "--observed-version", "2.1.318")[0], 0)

    def test_require_authorized_follows_the_sheet_it_is_given(self):
        for label, sheet, code, text in (
                ("pending decision", controlled_sheet(FIRST_SIX, pending=["authorize the rest"]), 1, "launch authorized: NO"),
                ("first six only", controlled_sheet(FIRST_SIX), 1, "launch authorized: NO"),
                ("everything in scope", controlled_sheet([f"r{i:02d}" for i in range(1, 13)]), 0, "launch authorized: yes")):
            with self.subTest(label), mock.patch.object(ce.preflight, "load", return_value=sheet):
                got, out, _ = self.cli("preflight", "--check", "--observed-version", "2.1.318", "--require-authorized")
                self.assertEqual(got, code)
                self.assertIn(text, out)

    def test_the_sheet_rejects_drift_bypass_and_widening(self):
        doc, protocol = pf.load(), pf.PROTOCOL_PATH.read_text("utf-8")
        schedule = ce.load_json(ce.SCHEDULE_PATH)

        def problems(mutate, version=None):
            changed = copy.deepcopy(doc)
            mutate(changed)
            return pf.validate(changed, protocol, schedule, version)

        self.assertTrue(problems(lambda d: None, "2.1.999"))
        self.assertTrue(problems(lambda d: d["permissions"]["fixed_flags"].append("--dangerously-skip-permissions")))
        self.assertTrue(problems(lambda d: d["permissions"].update(mode="bypassPermissions")))
        self.assertTrue(problems(lambda d: d["permissions"]["allowed_tools"].append("WebFetch")))
        self.assertTrue(problems(lambda d: d["permissions"]["allowed_tools"].remove("Skill")))
        self.assertTrue(problems(lambda d: d.update(runs=24)))
        self.assertTrue(problems(lambda d: d["limits"].update(lot_estimate_ceiling_usd=999)))
        self.assertTrue(problems(lambda d: d["limits"].update(budget_kind="invoice")))
        self.assertTrue(problems(lambda d: d["capture"]["encodings_observed"].pop()))

    def test_the_lot_is_authorized_only_when_every_run_is_in_scope_and_nothing_is_pending(self):
        doc = controlled_sheet([f"r{i:02d}" for i in range(1, 13)], pending=["a decision"])
        self.assertFalse(pf.authorization(doc)["launch_authorized"])  # a decision is still pending
        doc["authorization"]["owner_decisions_pending"] = []
        self.assertTrue(pf.authorization(doc)["launch_authorized"])
        doc["authorization"]["additional_spend_authorized_usd"] = 1  # paid usage is never part of this authorization
        self.assertFalse(pf.authorization(doc)["launch_authorized"])

    def test_a_partial_authorization_covers_only_the_runs_it_names_and_no_paid_usage(self):
        doc = controlled_sheet(FIRST_SIX, pending=["authorize the rest"])
        self.assertEqual(pf.authorization(doc)["authorized_runs"], ["r01", "r02", "r03", "r04", "r05", "r06"])
        for run in ("r01", "r02", "r03", "r04", "r05", "r06"):
            self.assertTrue(pf.authorization_for(doc, run)["authorized"])
        for run in [f"r{i:02d}" for i in range(7, 13)] + ["r01-R1", "r04-R1", "r99", ""]:
            with self.subTest(run):
                self.assertFalse(pf.authorization_for(doc, run)["authorized"])
        self.assertEqual(doc["authorization"]["additional_spend_authorized_usd"], 0)
        self.assertTrue(doc["authorization"]["subscription_usage"]["authorized"])
        self.assertEqual(doc["authorization"]["estimate_limit_usd_per_run"], 5)
        self.assertFalse(pf.authorization(doc)["launch_authorized"])
        for change in (lambda d: d["authorization"].update(additional_spend_authorized_usd=5),
                       lambda d: d["authorization"]["subscription_usage"].update(authorized=False)):
            changed = copy.deepcopy(doc)
            change(changed)
            for run in ("r01", "r02", "r03", "r04", "r05", "r06"):
                self.assertFalse(pf.authorization_for(changed, run)["authorized"])
        protocol, schedule = pf.PROTOCOL_PATH.read_text("utf-8"), ce.load_json(ce.SCHEDULE_PATH)
        for bad in (lambda d: d["authorization"]["subscription_usage"]["scope_runs"].append("r01-R1"),
                    lambda d: d["authorization"].update(additional_spend_authorized_usd=5),
                    lambda d: d["authorization"].update(paid_usage="allowed"),
                    lambda d: d["authorization"].update(estimate_limit_usd_per_run=60)):
            changed = copy.deepcopy(doc)
            bad(changed)
            self.assertTrue(pf.validate(changed, protocol, schedule), "an inconsistent authorization was accepted")

    def test_the_rendered_sheet_states_what_the_spend_is_and_the_separation(self):
        text = pf.render(controlled_sheet(FIRST_SIX, pending=["authorize the rest"]))
        for needle in ("client_estimate", "not an invoice", "Read Edit Write Glob Grep Bash PowerShell Skill",
                       "utf-16-le-bom", "LOT AUTHORIZED: NO", "Runs authorized: r01, r02", "Additional spend authorized: 0 USD",
                       "observed, not enforced", "Stop the lot when"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
