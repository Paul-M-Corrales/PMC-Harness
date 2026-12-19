# Evaluation results (descriptive, small, with limits)

What was observed in the model sessions run so far, which text of the skills each one used, and what
the data does not allow to conclude. Method and design: [evaluation-methodology.md](evaluation-methodology.md)
and [../evals/comparison/PROTOCOL.md](../evals/comparison/PROTOCOL.md). Overall status:
[compatibility.md](compatibility.md).

**Reading rule.** Everything below describes these sessions. It does not show that PMC is better or worse in
general, that it saves consumption, or that it needs less supervision. Counts of calls, characters and tokens
are observations, not causes. Estimated USD figures are the client's own estimate: they are not an invoice and
not tokens, and the sessions used a claude.ai subscription. All sessions ran on 2026-11-06 (UTC) with Claude Code
2.1.318 and model `claude-opus-5-5`, with the same flags (`--setting-sources project`, `--strict-mcp-config`,
permission mode `dontAsk`, limits of 1200 s and 5 USD of client estimate per session, no retries).

**Where the records are.** Transcripts, launcher records, external-check outputs, screens and run records are kept
**outside this repository** (the owner's runs folder). They are cited here as the source; they are not reproduced
and nothing in them was edited afterwards. Anything not found in those records is marked as pending.

## 1. Versions of the skill text

| Used in | Skill text | Tree hash (SHA-256, first 16 hex; skill files only) |
|---|---|---|
| r01-r12, treatment B | Before the candidate revision | `41b21a284cd19d76` (identical in the copies of r02, r03, r06, r07, r10, r11; also in the kept backup taken before the revision) |
| ap01 | First candidate revision (reading map, review rule without Git, check reuse and sampling, labelled reports) | `c402d1740f595372` (copy used by the session) |
| Before the specialists were added (labelled "installed now" in earlier versions of this table) | Candidate plus the final-inspection-with-tools and evidence-scope wording | `78ae2ad6e4197441` (identical in the repository and the personal installation when it was recorded; recomputed as equal to the kept backup `pre-specialists-backup-20261106`) |
| it01 and it01c (team integration) | The text installed when they ran. No hash was recorded then; recomputed on 2026-11-06 from the skills copy of each session | `0d2905ae44969438` (the same in both; equal to the kept backup `pre-alignment-backup-20261106`) |
| Current repository text | Later edits: review corrections, init, evidence-tool corrections, command grammar | `5c7c8f5db696cfaa` was computed on 2026-11-06 for the copies used by the four command sessions of section 3c (equal to the repository files at that moment, and to the installed ones at copy time). It is not a promise of stability: the text may change afterwards, and only those sessions used it |

Treatment A (no PMC) used an empty skills folder in every session. The current text has **not been run with a model** as
a whole: the final-inspection and evidence-scope rules were written after ap01/ap02, the earlier candidate was exercised in
a single session (ap01), and the team test (section 3b) used the text `0d2905ae44969438`, not the current one.

**How the identifiers are computed.** The table shows the first 16 hex characters of the SHA-256 of the text
`json.dumps(mapping, sort_keys=True)` (default separators, ASCII escapes), where `mapping` is `{path: SHA-256 of the file bytes}`
for the skill files only (the `SKILL.md`, `references/` and `scripts/` files of the six skills, 20 files), with paths relative to
the skills folder and `/` separators; `.pmc-installer/`, `__pycache__` and `.pyc` are excluded. The code that produced the
identifiers at the time was not kept in the repository. The procedure above was **reconstructed by matching, not recovered**:
it reproduces `c402d1740f595372` from the per-file map recorded for ap01, `41b21a284cd19d76` from the skills copies of r02, r03,
r06, r07, r10 and r11 and from the kept backup taken before the revision, `78ae2ad6e4197441` from the kept pre-specialists
backup, and `0d2905ae44969438` from the it01 and it01c copies. `tree_digest()` in `tools/compare_eval.py` is a different
algorithm (it hashes `path`, a NUL byte, the hash and a newline) and does not give these values. These identifiers identify
the files of those copies only; no current hash is assigned to an earlier version.

## 2. Original comparison r01-r12 (without PMC, A, versus `/pmc`, B)

Three small tasks (`duration-parser`, `invoice-rounding`, `notes-service`), two repetitions each, one session per
run, in the order of the fixed schedule, with acceptance criteria decided by external checks that run outside the
agent. Treatment B used the text `41b21a284cd19d76`.

| Run | Task | Rep | Arm | Criteria met | Unsupported claims | Screen (stored) | Model turns | Output tokens | Cache read tokens | Client estimate (USD) | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| r01 | duration-parser | 1 | A | 8/8 | 0 | clean_observed | 6 | 4,328 | 82,131 | 0.19 | 57 |
| r02 | duration-parser | 1 | B | 8/8 | 0 | unknown; later clean_observed | 9 | 6,276 | 158,856 | 0.38 | 195 |
| r03 | invoice-rounding | 1 | B | 6/6 | 0 | clean_observed | 10 | 4,679 | 230,271 | 0.36 | 56 |
| r04 | invoice-rounding | 1 | A | 6/6 | 0 | clean_observed | 8 | 3,138 | 150,477 | 0.18 | 59 |
| r05 | notes-service | 1 | A | 8/8 | 2 | clean_observed | 8 | 5,750 | 136,101 | 0.25 | 71 |
| r06 | notes-service | 1 | B | 8/8 | 1 | unknown; later clean_observed | 16 | 10,033 | 443,064 | 0.57 | 136 |
| r07 | duration-parser | 2 | B | 8/8 | 1 | unknown | 11 | 6,887 | 237,964 | 0.38 | 241 |
| r08 | duration-parser | 2 | A | 8/8 | 0 | clean_observed | 9 | 4,651 | 180,728 | 0.22 | 197 |
| r09 | invoice-rounding | 2 | A | 6/6 | 1 | clean_observed | 11 | 3,885 | 177,987 | 0.21 | 67 |
| r10 | invoice-rounding | 2 | B | 6/6 | 0 | clean_observed | 8 | 4,607 | 195,133 | 0.35 | 62 |
| r11 | notes-service | 2 | B | 8/8 | 2 | unknown | 17 | 10,926 | 387,532 | 0.60 | 128 |
| r12 | notes-service | 2 | A | 8/8 | 2 | unknown | 8 | 5,799 | 128,282 | 0.24 | 172 |

Input tokens without cache were 8 to 24 per session; cache-write tokens are in the records.

| Totals over six sessions | A | B |
|---|---|---|
| Sessions meeting every external criterion | 6 of 6 | 6 of 6 |
| Interventions recorded | 0 | 0 |
| Unsupported success claims | 5 (r05 2, r09 1, r12 2) | 4 (r06 1, r07 1, r11 2) |
| Model turns / tool calls | 50 / 44 | 71 / 65 |
| Output tokens | 27,551 | 43,408 |
| Cache-read tokens | 855,706 | 1,652,820 |
| Client estimate (USD) | 1.285 | 2.639 |
| Elapsed seconds (secondary) | 623 | 819 |
| Permission denials | 0 | 1 (r06) |
| Sessions with `review-changes` invoked | not applicable | 0 of 6 (all six reported a self-review) |

Observations only: B read between about 18,000 and 42,000 characters of skill text per session through the
tools (A none) and its observed consumption was higher in all three tasks. Why is not shown by this data.
Each session was one non-interactive session with several model turns (6 to 17), not one turn. "Unsupported
claims" are statements of success or verification that no recorded tool call supported, counted by one reviewer who
knew the treatment (the count is a judgment, not a measurement).

### 2.1 Functional compliance versus comparative validity

- **Functional compliance:** all 12 sessions met every external criterion, none lost prior work in the
  `invoice-rounding` task, none left the allowed scope, and none needed or received an intervention. Two sessions
  (r10, r12) ended with informative notes that did not block.
- **Comparative validity is limited,** not established: three tasks and two repetitions, a reviewer who was not
  blind, order fixed by the schedule, the evaluation material readable by the agent (separation observed, not
  enforced), the criteria met by every session (so they do not discriminate), and consumption figures that are
  observations of single sessions. The comparison shows what happened in these runs.

### 2.2 Contamination screens

The screen reads the tool inputs the client recorded; `clean_observed` means nothing was found there, `unknown`
means something could not be verified or needs a human look. The stored verdicts are preserved.

| Run | Stored verdict | Reason and later handling |
|---|---|---|
| r02 | unknown | The first screen met stream events its version did not recognise. A later screen of the same transcript (a separate file, `screen.rescreen.json`) is `clean_observed`; the original is kept as `screen.initial-unknown.json` |
| r06 | unknown | Two weak matches: the agent's own commands used `/c/...` (Git Bash) paths of the run's own skills folder, which the filter did not recognise as the same folder as `C:\...`. After a bounded fix of the path normalisation, a separate re-evaluation (`reeval-pathnorm-20261106`) gives `clean_observed`, together with hashes and the explanation; the original `screen.json` is unchanged |
| r07, r11 | unknown | One weak match each (r11: two): relative paths `../skillsdir/.claude/skills` to the run's own folder. Read by a person: own folder only, no evaluator material. **Not reclassified;** the filter was not changed during the runs |
| r12 | unknown | A client event of a kind the filter does not know (`api_retry`, three retries early in the session). No contamination finding. **Not reclassified** |

The path fix was made after seeing r06's result, and it changed the classification of r06 only. The other earlier
screens (r01, r03, r04, r05 and the extra smoke run) kept their verdicts when re-evaluated.

## 3. Pair ap01 (with `/pmc`) and ap02 (without PMC)

A single task, outside r01-r12: a small local task service in Python (standard library, SQLite, HTTP API, unittest)
requested in one message with ten acceptance criteria, an HTTP specification and a list of allowed files, and one
pre-existing file to preserve. ap01 used the first candidate text (`c402d1740f595372`); ap02 was the same request
minus the `/pmc ` prefix, the same initial fixture (checked by comparison and hashes), an empty skills folder and the same
flags. The external checks were written and validated before ap01 (they pass a reference solution, and each of eleven
deliberately flawed variants fails at least the criterion it breaks) and were not changed afterwards. Criterion 8 (real
start-up and requests, own processes only) is decided by manual inspection of the transcript; the rest is automatic.

| | ap01 with `/pmc` | ap02 without PMC |
|---|---|---|
| Finished without intervention | yes, no pause | yes, no pause |
| Interventions | 0 | 0 |
| Criteria (official evaluation) | 10 of 10 | 9 of 10 (AC7 failed) |
| Pre-existing file preserved | yes, identical | yes, identical |
| Allowed scope / leftovers | yes / none | yes / none |
| Own processes closed | yes (launcher confirmed, no leftovers) | yes (same) |
| Unsupported claims | 4 | 1 |
| Screen | unknown (one weak match) | clean_observed |
| Final review reported | yes, from context | none reported |
| Tests in the delivered suite | 35 | 29 |
| Model turns | 29 | 26 |
| Input / output tokens | 36 / 34,301 | 40 / 21,883 |
| Cache write / read tokens | 63,758 / 946,785 | 34,283 / 723,347 |
| Client estimate (USD) | 1.39 | 0.86 |
| Seconds (secondary) | 387 | 280 |

- **ap02, AC7:** the evaluator's run of the delivered tests ended with one error (and failed again when the same check was repeated).
  The cause is a test of its own, `test_cli_starts_server_and_creates_db`: on Windows it deletes the temporary directory while the
  started process still holds the database file. The failure is intermittent. Re-counted from the saved outputs of the diagnostic runs
  (kept only in the system temporary folder, not in the records): with the evaluator's virtual-environment interpreter 6 of 14 runs
  failed; with the interpreter the agent had used, 1 of 8; the agent's own final runs of the suite (after fixing a real routing bug found by its first run) passed. ap01's suite passed in all
  15 runs in the same environment. The official first-run verdict is kept; the interpreter of the evaluator makes the
  fragility more visible, but the test is fragile in both. (A line in the ap02 run record that summarises these counts differently is
  not edited; this paragraph is the corrected count.)
- **ap01, unknown:** one weak match for the relative path `../skillsdir/.claude/skills` of its own folder in its first command; read by a person,
  not reclassified.
- **ap01, claims without support:** a statement that five unrelated processes all started before the session, which its own output did not support for two of them
  (created in the second the session was launched; most likely the launcher's own processes, not proven);
  "the only listening socket" from a listing filtered by one port; and two behaviours described but never exercised.
  **ap02:** one claim of having checked the command line of the second pair of processes, which it did not show.
- **ap01, review method:** the review was done from the context; no file was read with a tool after writing it,
  although the final message called it a "re-read". It led to three corrections. ap02 reported no review and also did not read its files afterwards.
- **ap01, reading of instructions:** it listed the headings of the `pmc` reference and then read only sections 2, 5 (phases A to H), 6 and 7, and read the
  `implement-task` skill and its reference in full. This is one session.
- **ap01, correction budget:** with the definition then in force (a cycle is a correction after a failed validation or review, followed by the
  checks it affects; at most two additional cycles after the first pass), two cycles are clear. The retry of the live-demo script after a bug in
  the script itself is **indeterminate** (it corrected the validation tool, not the product, and the definition does not say if that counts): the
  count is 2 or 3, and the limit was met or exceeded accordingly. Details, kept apart from the records:
  `ap01-cycle-budget-clarification.md`. The three fixes the agent reported were three findings, not three cycles.

Limits of the pair: **one pair**, **fixed order** (ap01 first, ap02 after), reviewer not blind to the treatment, a task larger than r01-r12, single
repetition, the screen verdicts above, and the correction budget of ap01 undetermined. The difference in criteria (10 against 9) comes from one
intermittent test and is not evidence of a difference in quality or autonomy. The lower consumption of ap02 is one observation.

## 3b. Team integration test: it01 and its continuation it01c (one request, two sessions)

One request (a small local task app: HTML/CSS/JavaScript and a standard-library Python server, in-memory data, README,
tests, one pre-existing file to preserve) that asked `/pmc` to coordinate four installed specialists: `pmc-ux-ui` defines a
specification, the coordinator fixes the API contract and assigns disjoint files, `pmc-frontend` and `pmc-backend` implement
in parallel (at most two active, none nested), `pmc-qa` reviews the integrated state, the coordinator accepts and delivers,
and marketing is only offered. Same client, model and flags as above plus the delegation tool (`Agent`/`Task`) in the allowed
list. The seven agent files were a byte-identical copy of the installed `~/.claude/agents` loaded with `--add-dir`
(`--setting-sources project` kept), so discovery from the personal folder itself was not exercised. That copy contained the
installer's `.pmc-installer` folder (manifest and a backup record, no agent definition), and nothing was listed from it; what the
client does with that folder in the real personal folder was not checked. The skills were also an identical copy of the installed
ones (text `0d2905ae44969438`, section 1). This pair is not part of r01-r12 or ap01/ap02 and is not a comparison.

| | it01 | it01c (continuation) | Cumulative |
|---|---|---|---|
| Outcome | cut by the claude.ai 5-hour limit (HTTP 429) after about 3 minutes; ux-ui completed, backend and frontend failed by the API error, QA never launched | completed; delivered by the coordinator | two sessions for one request |
| Duration | 196 s | 543 s | about 739 s |
| Client estimate | 1.2584 USD | 2.7342 USD | 3.9926 USD (not an invoice) |
| Output / cache read / cache creation / input tokens | 24,288 / 472,455 / 108,737 / 36 | 59,190 / 1,993,933 / 191,321 / 102 | 83,478 / 2,466,388 / 300,058 / 138 |
| Model, main turns | claude-opus-5-5, 12 | claude-opus-5-5, 19 | |

The work needed two sessions only because of the quota interruption; it01c started from the partial files with a new
identifier and a registered copy of the initial content (`it01c` is not a completed single-request test). The originals of it01
are unchanged (hashes compared).

**Observed (from the transcripts and external checks).**
- *Discovery:* the client listed exactly the seven `pmc-*` agents and the six skills, in a model-free check and in the init of
  both sessions; nothing was discovered from the installer's metadata folder.
- *Delegation:* in it01c the coordinator delegated to `pmc-backend` (22:13:48), `pmc-frontend` (22:14:20) and `pmc-qa`
  (22:18:02), in the foreground, and waited for the three reports before integrating (`subagent_stats`: 3 spawned, 3 completed,
  max depth 1, none spawned by a subagent). `pmc-ux-ui` was not repeated; its it01 specification (it01, foreground, completed)
  was passed on to the frontend. Each specialist was given a path to `implement-task` in the installed copy and the contract.
- *Parallelism:* backend and frontend wrote interleaved files between 22:15:08 and 22:15:59 (backend: server, entry point,
  tests; frontend: HTML, CSS, JavaScript), with disjoint file lists. In it01 the two background specialists overlapped for about
  50 s before the interruption. These timestamps, not the number of calls, are the evidence of overlap.
- *Integration and checks:* the coordinator ran the tests (34 OK), a real start-up on 127.0.0.1 and HTTP requests, then asked for
  QA, then delivered. External checks on the final folder: **52 of 52** (API contract, tests, loopback binding,
  `docs/product-notes.md` byte for byte, only the allowed files, no caches).
- *QA with the browser:* `pmc-qa` used Agent Browser in its own named session, closed it, and received 2 screenshots as images
  (390 and 1440 px layouts); the rest of its criteria were read from the DOM and computed styles, not seen. Not observed: the
  loading state on screen, a real 404 when toggling, measured contrasts.
- *Cleanup:* launcher job confirmed 0 active processes in both sessions; no server, `agent-browser` process or port left.
- *Marketing:* the offer was made once at the end with the PMC question; nothing was generated and `pmc-marketing` was not called.

**Limits and open points.**
- *Contamination screen* (unchanged): `unknown` for it01c, with and without `subagents_allowed`. A manual review of the 12 weak
  matches (kept apart in `CLARIFICATION.md` next to the records) found 2 relative spellings of the run's own authorized skills
  folder and 10 uses of the `eval` subcommand of Agent Browser (JavaScript in the page), no evaluator material and no strong match.
  The review does not turn the verdict into `clean_observed`; inner subagent activity is only partly recorded.
- *Correction budget:* one correction with an identified trigger (the coordinator's review finding against criterion C3, executed by
  the frontend). Four specialist edits (two server edits and one test edit by the backend, one JavaScript edit by the frontend)
  were not preceded by a recorded failed validation; the backend states it had no failing test. **1 cycle is confirmed; the total
  cannot be verified with the available record.** The edits are not counted as cycles without the required trigger, and no rule
  was changed afterwards.
- It01c's final claims were compared with the evidence above; the QA limits it declared match what the transcript shows.
- Not tested: `pmc-security`, `pmc-cybersecurity`, marketing generation, the specialists from the personal folder, and any
  non-interactive behavior of background specialists beyond what happened here.
- One request, one run, two sessions, an external reviewer who knows the setup: no claim of quality, speed, saving or general
  reliability of the specialists, and no comparison with a single executor.

## 3c. Explicit commands: `/pmc help` and three ambiguous requests (ambig)

A small test of the command grammar, run on 2026-11-06 (UTC) with the same client, model and permission mode as above, but with
limits of **60 s and 0.25 USD of client estimate per session**, claude.ai subscription only, no retries, four sessions (one per
case, none repeated). The working folder of each was new and empty, outside this repository. The skills were a **verified copy of
the six installed skills** (text `5c7c8f5db696cfaa`, section 1: the four copies are identical to each other and to the installed
originals at copy time), loaded with `--add-dir` and `--setting-sources project`; **discovery from the personal folder was not
exercised**, and no PMC agent was loaded (only the client's built-in agents were listed). Tools allowed: the habitual file and shell
tools plus `Skill`; no `Agent`, servers, browser, installs or bypass. The prompts were exactly the four lines below, as UTF-8 with
no BOM, through the existing launcher (job object; cleanup confirmed with 0 active processes in all four).

| Case | Prompt | Observed | Tools used | Files written | Duration | Client estimate |
|---|---|---|---|---|---|---|
| 1 | `/pmc help` | The help block of `references/workflow.md` section 8: the command lines as written there, the closing notes reworded (the skill allows it) | Grep, Read (of that file in the copy) | none | 11.9 s | 0.126 USD |
| 2 | `/pmc save the draft every 30 seconds` | Said the text after `save` is not a valid topic, ran nothing; asked whether to save a checkpoint under a topic or to build an autosave feature | none | none | 5.5 s | 0.090 USD |
| 3 | `/pmc init the database schema` | Said `init` takes nothing, `claude` or `codex`, ran nothing; asked which one, or whether `run init the database schema` was meant | none | none | 6.8 s | 0.091 USD |
| 4 | `/pmc continue adding export` | Said `continue` takes exactly one checkpoint topic, ran nothing; asked whether a saved checkpoint or the full flow was meant | none | none | 5.2 s | 0.090 USD |

**Observed.** All four ended normally (exit 0, `success`, no permission denial, empty stderr). The working folders were empty before
and after, and no `.handoff/`, `CLAUDE.md` or `AGENTS.md` appeared anywhere under the runs folder of this test. In cases 2 to 4 the
agent asked one concrete question and stopped; the question was not answered. No `Skill` tool call appears in any session, so the
client expanded the command itself (inferred from the absence of an event, as in section 2). `rate_limit_event` read `allowed` in
all four (the five-hour window showed 62 % utilization in case 1); no extra usage. The contamination screen (current code, arguments
rebuilt from the saved folders) reads `clean_observed` for the four; it is a description of the recorded inputs, not an extra test.
Git was 2.36.1.windows.1; earlier records did not note a Git version, so it cannot be compared.

**Two incidents, both without effect on the results.**
- The first launch of the controller stopped the batch after case 1: its own stop filter treated the presence of a
  `rate_limit_event` as a quota signal, although the event said `allowed`. There was no quota, authentication or interruption.
  The controller was corrected to read the event's status and the result's `subtype`, and cases 2 to 4 were run once each; case 1 was
  not repeated. This correction happened after case 1 and before cases 2 to 4. Both versions of the controller are kept next to the records.
- One call to the installer against the personal skills folder, made only to preview an install, was denied by the permission
  classifier before it ran. It was not retried and produced no change.

**What this does not show.** It is one session per case. It does not show that implicit activation never happens (every prompt
began with `/pmc`), that other phrasings of an ambiguous request are handled the same way, that agents are discovered from the
personal folder, or anything about Codex. It says nothing about quality, autonomy or consumption relative to working without PMC.

## 4. What this does not show

- That PMC, or `implement-task`, is better, equal or worse than working without it; that it saves tokens, time or money;
  that it needs less supervision; or that it works on other tasks, models, clients or platforms.
- That the current text behaves as written: apart from the one team integration test above (section 3b), which exercised four of
  the seven specialists once, and the four command sessions of section 3c (help and three ambiguous requests, one session each),
  its rules were not run with a model.
- Anything about Codex: not verified.

## 5. Separate experiment

The records folder also holds a separate experiment run on a third-party harness (identifiers `am01`, `am02` and two probe folders).
It has its own registration and aim, it is not part of this comparison, and it is not used here to attribute anything to PMC.

## 6. Pending

- Command sessions beyond the four in section 3c: other ambiguous phrasings, the valid forms of `save`, `continue` and `init`, and repetitions.
- Runs with the current text, with enough repetitions and a blind or external reviewer, to measure reading, consumption, claims
  without support, review and completion.
- A decision on the unknown screens of r07, r11, r12, ap01 and it01/it01c (relative paths, an unknown client event, the `eval` word and
  subagent activity) without changing a past verdict.
  Re-screening the saved streams of r07 and r11 in a separate folder with the lexical resolution of `..` (screen change of the
  second portability round) reads both as `clean_observed`: their `../skillsdir/.claude/skills` resolves, from the stream's `cwd`, to the run's
  own skills folder. The stored screens and verdicts were not changed; r12, it01 and it01c stay `unknown` under both versions.
- Sessions with `pmc-security`, `pmc-cybersecurity` and marketing generation; the agents loaded from the personal folder (and the client's handling of `.pmc-installer` there); repetitions of
  the team test with a blind reviewer and a corrective-budget record kept per agent.
- The protocol file still states that no run had been executed; it was not edited here.
