# Compatibility

## Status: PARTIAL, NOT GENERALLY VERIFIED

The collection has six skills: `review-changes`, `plan-task`, `handoff`,
`qa-browser`, `implement-task` and `pmc` (the main entry point, which routes to
the other five). Basic runs of the autonomous `pmc` flow were reported (below).
Save/resume, `/pmc continue`, `/pmc doctor` and local evidence were reported by Paúl as used in earlier chat sessions;
versions and traces were not recorded and none of that use was re-observed here. Staged execution has no reported run.
The Python tools behind `doctor` and evidence also have unit tests. The evidence below does not extend to the current
version. Some skills have had
manual runs in Claude Code, reported by Paúl (below). Those runs are not a
compatibility guarantee, and they are not comparative benchmarks. Separately, recorded sessions
with Claude Code 2.1.318 and `claude-opus-5-5` exist: a small descriptive comparison of 12 sessions (3 tasks, without
PMC versus `/pmc`, run on the skill text before the candidate revision) and one pair of sessions (ap01 with
`/pmc`, ap02 without) on the first candidate text. They are summarised below and detailed, with the skill-text
hashes and limits, in [evaluation-results.md](evaluation-results.md); they support no general claim. The current text of
`pmc` and `implement-task` also contains the final-inspection and evidence-scope rules, which have **not been
run with a model**; the repository is also ahead of the personal installation (see "Evidence levels"). Optional specialist agents (UX/UI, frontend, backend, QA, security, cybersecurity, marketing) are
native Claude Code definitions in `agents/`, described in [specialists.md](specialists.md) and installed in the owner's personal
folder on 2026-11-06. One functional integration was observed over two sessions (the first interrupted by the subscription quota):
UX/UI, frontend, backend and QA were used, with parallel writes, integration, visual QA and the marketing offer; **Security,
Cybersecurity and marketing generation are untested**. They were discovered through an identical copy loaded with `--add-dir`, not
directly from the personal installation. The contamination screen stays `unknown` (warnings clarified manually; subagent activity only
partly recorded). The installer, `doctor` and validator can inventory, install and check them in an explicit folder. Codex and any general quality improvement are **not verified**.

## Evidence levels (what each kind of statement rests on)

Installation is not discovery, and discovery is not behavior. State as of 2026-11-06.

| Level | Established | Not established |
|---|---|---|
| 1. Tools checked by tests | Unit tests with temporary directories, mocks and throwaway Git repositories for the validator, installer, doctor, evidence tool, scoring and comparison tools. Since 0.1.1 the suite runs in GitHub Actions on Ubuntu, Windows and macOS with Python 3.11 and 3.13: 664 tests, 0 failures (2026-12-19). The validator reports 6 skills and 7 agent files without errors (structure only) | Model behavior; Claude Code use on Linux/macOS; that a passing check means a skill or agent is good or safe |
| 2. Personal installation, compared by hash | The six skills (`~/.claude/skills`) and the seven agents (`~/.claude/agents`) were installed and later updated with `tools/install_skills.py` (preview first, backups and manifests kept) and compared by SHA-256 with the repository. A later comparison found the seven agents identical and the personal `pmc` behind the repository in four files (`SKILL.md`, `references/workflow.md`, `references/evidence.md`, `scripts/evidence.py`): later edits not installed yet | That the client discovers the agents from that folder; any behavior |
| 3. Discovery observed in a copy loaded with `--add-dir` | In it01 (a model-free precheck and the init event of both sessions) the client listed exactly the seven `pmc-*` agents and the six skills from a byte-identical copy of the installed folders placed under the test directory (`--setting-sources project` kept). That copy contained the installer's `.pmc-installer` folder (a manifest and a backup record, no agent definition) and nothing was listed from it | Discovery straight from `~/.claude/agents`, and how the client treats `.pmc-installer` in that real folder: the observation concerns the copy only |
| 4. Integration observed (it01 and it01c) | One request over two sessions (the first cut by the subscription quota): UX/UI, frontend, backend and QA used; backend and frontend wrote in parallel (timestamps); 52 of 52 external checks; QA saw two screenshots; marketing only offered. The skill text of both sessions, recomputed from their copies, is `0d2905ae44969438` (it was not recorded at the time and is not the current text) | Screen `unknown`; corrective-budget total not verifiable (1 cycle confirmed); one request, one reviewer who knows the setup; no comparison with a single executor; no effect on quality, speed or consumption is shown |
| 5. Not tried with a model | `pmc-security`, `pmc-cybersecurity`, marketing generation, `/pmc init`, the command grammar of `save`, `continue` and `init`, the current rules of the evidence tool, the final-inspection and evidence-scope rules, staged execution, the effect of `disable-model-invocation` on `pmc` and `handoff` in a real client, any use with Codex | |

Details: [evaluation-results.md](evaluation-results.md) (records, hashes, limits) and [specialists.md](specialists.md).

## Skills and external tools

A skill is a folder of instructions in this repository. An external tool is
software the skill asks the agent to use; it is not part of this repository and
is never installed by a skill.

| Item | Kind | Notes |
|---|---|---|
| `review-changes`, `plan-task`, `handoff`, `qa-browser`, `implement-task`, `pmc` | skill | `pmc` needs the other five installed beside it |
| Agent Browser 0.41.2 | external tool | used by `qa-browser`; installed separately; tested on Windows with Chrome |
| Git | external tool | used by `review-changes` and `handoff` |
| Python 3 and PyYAML | external dependencies | needed by `tools/doctor.py` and `tools/validate_skills.py`, including the copies packaged in `skills/pmc/scripts/`; never installed by a skill or by `pmc` |

## Local evidence (reported by Paúl, Claude Code)

The first rows are runs that happened in other sessions. This document records them as reported;
it does not claim they were re-observed, and no traces are kept under `evals/`. The skill text used in each
of those runs was not recorded. The last rows (the 12-session comparison and the ap01/ap02 pair) come from
recorded sessions whose transcripts and checks are kept outside the repository; their skill text is identified by hash in
[evaluation-results.md](evaluation-results.md).

| Skill | Reported run | Limits |
|---|---|---|
| `review-changes` | After the inventory, boundary and closing adjustments, a sessions test found 2 of 2 seeded defects; then a personal-install invocation and a partial review of another project. Manual evaluation against rubrics | Those runs were not recorded with `score.py`; no with/without-skill comparison |
| `plan-task` | Personal-install invocation that produced one ticket; later, a planning answer received through `pmc` with apparent routing | One run each; the final brevity adjustment had no independent test |
| `handoff` | `save` and `resume` in separate sessions on a fixture | Fixture only |
| `qa-browser` | A local counter page, which exercised daemon identification and process ancestry; then QA of a login flow in another local application | See "Changes not yet tested" |
| `pmc` | A planning answer was received after invoking it (the earlier version with explicit commands); routing to `plan-task` looks likely | No trace sufficient to confirm routing fully |
| `pmc` autonomous flow (`/pmc <request>`) | Basic runs reported by Paúl; no details, versions or traces were recorded here | Not a validation. `/pmc continue` was reported by Paúl as used (no versions or traces; not re-observed); staged execution has no reported run; the current text is untested |
| `pmc doctor` and the packaged diagnostic | The tools have unit tests (temporary directories and mocks) and ran in a development session against a personal install on Windows; use of `/pmc doctor` was reported by Paúl (no versions or traces; not re-observed here) | Untested as an integration: whether a model resolves the collection, picks a Python and reads the result as instructed is unknown |
| `pmc` local evidence (`tools/evidence.py`, `references/evidence.md`) | Use was reported by Paúl (no versions or traces; not re-observed here). The tool has unit tests with temporary directories and throwaway Git repositories; no run history is available here | Untested as an integration: whether a model authorizes, separates and records evidence as instructed is unknown |
| `implement-task` | None on its own. It was read and followed inside the six `/pmc` sessions of the 12-session comparison and in ap01 (rows below) | Not a validation of the skill alone; those sessions used earlier texts than the current one |
| Small comparison, without PMC (A) versus `/pmc` (B), 12 sessions (r01-r12) | Three tasks, two repetitions, one session per run, skill text `41b21a284cd19d76` for B. All 12 sessions met every external criterion, with no intervention. Observed: B read about 18k to 42k characters of skill text per session (A none), and its output tokens, cache-read tokens and client cost estimate were higher in every task; no B session invoked `review-changes` (all six reported a self-review); unsupported success claims A 5, B 4; contamination screens: 5 first `unknown`, 2 (r02, r06) later `clean_observed` in separate re-evaluations, 3 (r07, r11, r12) still `unknown` | Records kept outside the repository. Reviewer not blind, fixed order, separation observed and not enforced, criteria that every session met: functional compliance is not comparative evidence. No claim of superiority, saving or lower supervision |
| Seven specialist agents (`pmc-ux-ui`, `pmc-frontend`, `pmc-backend`, `pmc-qa`, `pmc-security`, `pmc-cybersecurity`, `pmc-marketing`) | One two-session integration (it01 interrupted by the quota, it01c completed): UX/UI, frontend, backend and QA used; frontend and backend wrote in parallel with disjoint files; 52 of 52 external checks; QA used Agent Browser and saw two screenshots; marketing offered once, nothing generated. Definitions also accepted by `claude plugin validate agents`. Details: [evaluation-results.md](evaluation-results.md) | Discovery only through an identical copy with `--add-dir`; screen `unknown`, subagent activity partly recorded; corrective budget: 1 cycle confirmed, total not verifiable; Security, Cybersecurity and marketing generation untested; delegation limits remain instructions; no effect on quality, speed or consumption is shown. Codex not verified |
| Pair ap01 (`/pmc`) and ap02 (without PMC), one task, one pair | Same request, fixture and flags; ap01 used the first candidate text (`c402d1740f595372`). Both finished without intervention. Official evaluation: ap01 10 of 10 criteria, ap02 9 of 10 (AC7: an intermittently failing test of its own suite). ap01's screen is `unknown` (relative path to its own skills folder); its correction budget is indeterminate between 2 and 3 cycles; its review was done from the context, not by re-reading files | One pair, fixed order (ap01 first), reviewer not blind, a task larger than r01-r12. Not evidence of a difference in quality or autonomy |

## Changes not yet tested

- `qa-browser`: the later fixes for PowerShell quoting of refs, exit-code
  checks and screenshot ordering. Daemon identification and ancestry were
  exercised in the counter test and are not listed here.
- `plan-task`: the final brevity adjustment had no independent test.
- `review-changes`: the inventory, boundary and closing adjustments were
  exercised by the sessions test above, but that is one seeded case, not a
  validation.
- Any other edit made after a reported run. Which version of each skill a run
  used was not recorded.
- The revision of `pmc` (economy section, reading map, review without a Git repository,
  reuse and sampling of checks, labelled final report) and of `implement-task`
  (economy section, reading map, sampling, reuse, labelled report), prepared from a
  diagnosis of the 12 sessions: exercised only in the single session ap01. The later
  final-inspection-with-tools and evidence-scope rules, in the current text, have not been run with
  a model. No change in consumption, quality or autonomy has been measured.
- The specialists and the coordination rules of section 5e of the `pmc` workflow, beyond the single two-session integration of
  UX/UI, frontend, backend and QA: discovery directly from the personal installation (it was observed through an identical copy with
  `--add-dir`), other hosts, repetitions, a blind review, the limits on active security checks (`pmc-security`, `pmc-cybersecurity`)
  and marketing generation. None of those was run.
- `pmc` beyond the single reported planning run: `review`, `qa`, `save`,
  `resume`, the help output, and the missing-sibling case.
- The `pmc` autonomous flow beyond the basic reported runs: the limit of two
  extra correction cycles, stop conditions, the rule that a request does not
  authorize writing `.handoff/`, and the distinction between a question and an
  execution request. They are guided by instructions; nothing enforces them, and
  host permission prompts may still appear.
- Staged execution, checkpoints written with `handoff`, and `/pmc continue`
  (verification of a checkpoint, no inherited permissions, unknown correction
  budget across sessions). Use of `continue` was reported earlier (no versions or traces; not re-observed); the current version is untested, apart from one session in which an ambiguous form (`continue adding export`) was asked about and not run (section 3c of the results).
- `/pmc init` (prepares `CLAUDE.md` or `AGENTS.md`): the valid forms are **not tried with a model**; one ambiguous form (`init the database schema`) was asked about and not run in one session ([evaluation-results.md](evaluation-results.md), section 3c). Its rules follow the Claude Code and
  Codex documentation read on 2026-11-06 (loading order and precedence; `AGENTS.md` read by Claude Code v2.1.277 or later only
  when no `CLAUDE.md` exists; the documented `@AGENTS.md` import; Codex reads `AGENTS.md`, not `CLAUDE.md`, with a 32 KiB default
  size limit whose scope the Codex documentation describes inconsistently). It was not run against either client, and
  generating an `AGENTS.md` does not verify PMC or its agents with Codex.
- `/pmc doctor` and the installed diagnostic at the start of long work: the
  derivation of the collection from the skill location, the Python resolution, the
  reading of exit codes (2 is incomplete, not invalid), and the rule not to claim
  integrity in installed-only mode. The Python tools themselves have unit tests; use of
  `/pmc doctor` was reported earlier without versions or traces, and the current instructions are untested.

- Local evidence (section "5d" of the pmc workflow): when a model asks for or infers
  authorization, how it keeps checkpoint and evidence authorizations apart, whether it
  records only checks it ran, and whether it supersedes stale checks. The tool refuses
  some secret shapes by heuristic; that is not a guarantee, and the record is neither
  authenticated nor tamper-proof. Earlier use was reported without versions or traces and is not re-observed here; the current instructions are untested.

## Implicit activation of `pmc` and `handoff` (`disable-model-invocation`)

`pmc` and `handoff` set `disable-model-invocation: true` in their frontmatter. The validator accepts that one field (a
boolean) as a documented Claude Code extension and still rejects every other unknown field. The personal installation has
not been updated with this change yet.

**Documented by the client** (Claude Code pages "Extend Claude with skills" and "Create custom subagents", read
2026-11-06; the local client is 2.1.318, and none of this was run by us):
- The field "prevents Claude from automatically loading this skill"; the skill's description is not in Claude's context and
  you run it by typing `/name`. Claude cannot invoke it on its own.
- A skill with the field cannot be preloaded into a subagent through the agent's `skills` field.
- A subagent can still invoke the project, user and plugin skills that are not disabled through the Skill tool, unless
  `Skill` is left out of its `tools` list or is in `disallowedTools`; `disallowedTools` is applied first, then `tools` is
  resolved against what remains.
- The pages describe the field as controlling who invokes a skill. They do not present it as a barrier against reading
  files, running commands or writing through other tools, and PMC does not treat it as one.

**Still instructions, not enforced by the field:** `pmc` reads the sibling skills by their file path from the same
installed collection (file reading, not the Skill tool); `save`, `resume` and `continue` keep the authorization rules of
`handoff`; the field adds, widens or replaces no authorization. The host's permission prompts are unchanged.

**Pending a real test:** that `/pmc ...` and `/handoff ...` still run as before in an installed copy and in `claude -p`;
that the model no longer starts them on its own; that the coordinator still reads the sibling instructions by path. A
structural test only shows that the frontmatter is well-formed and set on the two skills: it does not show that the client
prevents implicit activation. Secondary reports (GitHub issues 26251 and 24826, not reproduced here) mention a model reading
the field as "the Skill tool cannot be used for this skill" and a frontmatter validation error when uploading such a skill
to the Claude desktop app. **Codex and other Agent Skills clients: not checked and not verified.**

**Agents.** Of the seven definitions, only `pmc-backend` stopped listing `Skill`: it follows `implement-task` from a path
the coordinator gives it, by reading files, and never needs the Skill tool. `pmc-ux-ui` and `pmc-qa` keep it (they open a
local page through the `qa-browser` skill, which is not disabled). `pmc-frontend` and `pmc-marketing` inherit the session's
tools (everything except `Agent`); `Skill` is left inherited so that skills the host offers for visual or media work stay
available, and `pmc-frontend` may use `qa-browser`. `pmc-security` and `pmc-cybersecurity` have explicit lists without
`Skill`. See [specialists.md](specialists.md).

## What the documentation says

Taken from documentation read on 2026-11-05, not from tests.

| Topic | Claude Code | Codex |
|---|---|---|
| Project path | `.claude/skills/<skill>/SKILL.md` | `.agents/skills/<skill>/SKILL.md` |
| Personal path | `~/.claude/skills/<skill>/SKILL.md` | `$HOME/.agents/skills/<skill>/SKILL.md` |
| Symlinked skill folders | supported | supported |
| Invocation | `/<name>`; implicit by description | `$` mention or `/skills`; implicit by description |
| Frontmatter | all six standard fields accepted; extra fields exist | page documents `name` and `description`; optional `agents/openai.yaml` |
| `allowed-tools` | documented (pre-approval, not restriction) | not documented on the page read |
| `disable-model-invocation: true` | documented (read 2026-11-06): Claude cannot load the skill on its own; you run it with `/name` | not checked; not verified |

The standard requires `name` to match the directory name. This project follows
that rule, so every reading of the invocation rules gives the same name.

## What is verified here

- The six skills pass `tools/validate_skills.py` (structure and metadata only).
- The unit tests of the tools passed when last run, including that the copies of the
  tools packaged in `skills/pmc/scripts/` are byte-identical to `tools/doctor.py` and
  `tools/validate_skills.py`.
- `doctor` in installed-only mode checks structure and links; it says nothing about
  equality with a source. Only its compare mode, run with a real source root, can.
- None of this says anything about model behavior.

## What a compatibility claim would need

For each platform: client version, model, a recorded run showing the skill was
discovered and invoked, and output that conforms to the documented format. Until
such a run exists and is recorded under `evals/`, compatibility with Codex stays
NOT VERIFIED, and for Claude Code it stays limited to the reported runs above and the recorded sessions summarised there.

## Sources (read 2026-11-05)

- https://agentskills.io/specification
- https://code.claude.com/docs/en/skills
- https://developers.openai.com/codex/skills (redirects to
  https://learn.chatgpt.com/docs/build-skills)

## Release check 0.1.0 (2026-12-19, Windows 11)

With `--setting-sources project`, Claude Code listed the 6 skills and 7 agents from a project `.claude/` folder, and the guard refused to read a test `.env`. This covers discovery and the guard only, not the behaviour of the skills.
