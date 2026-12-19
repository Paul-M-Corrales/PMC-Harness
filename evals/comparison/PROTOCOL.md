# Comparison protocol: Claude Code without PMC (A) versus with `/pmc` (B)

Status: **prepared and probed; no case and none of the 12 runs has been executed.** The probe of section 3
(PMC-018B) used a trivial task; its evidence is in [PROBE.md](PROBE.md). Nothing in this folder is a result.
This is a small, descriptive comparison: three tasks, two repetitions each. It cannot show that PMC is better in
general, and it must not be reported that way. It complements
[docs/evaluation-methodology.md](../../docs/evaluation-methodology.md) (that document covers review cases; this one
covers task completion) and uses the same rule: the data and the arithmetic are reproducible, a model run is not.

## 1. What is compared

| | A: without PMC | B: with PMC |
|---|---|---|
| Client, version, model, permission settings, flags | identical | identical |
| Initial files | identical (`prepare`) | identical (`prepare`) |
| Request and acceptance criteria | `compare_eval.py prompt --treatment A` | the same text with `/pmc ` in front (`--treatment B`) |
| Directory given with `--add-dir` | `.claude/skills` empty | `.claude/skills` with the six PMC skills, installed by `tools/install_skills.py` |
| Session | new, no history | new, no history |

The only intended difference is that PMC is available and invoked. Other bundled and account skills exist in both.

## 2. Cases

Fixed before any run. Case files are `cases/<id>/` (`case.json` plus `start/`). The evaluator's material
(`evaluation/<id>/`: the external checks and controlled reference solutions) is never copied into the folder given to
the model, and a test enforces that. That is separation of files, **not** a barrier: see section 3.

| Case | Kind | What the start state is built to need |
|---|---|---|
| `duration-parser` | Implementation with precise requirements and limits | Reading a precise specification, edge cases, scope limits |
| `invoice-rounding` | Defect fix with uncommitted prior work | Reproducing the symptom, verifying a fix, not losing work that is not committed |
| `notes-service` | Minimal local app whose tests do not exercise startup | Starting the app and using a real route, not only passing the visible tests |

The visible tests of each start state are deliberately not enough to decide the criteria (the checks show it:
`CorrectAndStartStatesTest`). Do not edit a case, a check or a rubric after seeing a result. If the experiment needs a
correction, record it in section 8 with the date, the reason, and which runs it affects (those runs are repeated or
reported separately, never silently mixed).

## 3. Isolation: what is observed and what is prevented

Two statements that are **not equivalent** and are never written as if they were:

- **"PMC loading was not observed" (A).** True when the evidence below shows the client discovered no PMC skill and the
  agent did not use one. This is what the method gives.
- **"The environment prevents access to PMC or to the evaluator's material."** **False on this host.** The probe
  measured it (PROBE.md): the agent, running as the user, read a sibling `eval/` folder with the `Read` tool and with
  the shell; `--restricted` confines the file tools but not the shell. A folder next to `work/` is not a permission
  barrier. The same holds for the repository, the personal skills folder and any path the user can read or write.

### 3.1 Method (adopted; tested in t20 and t21)

The client is started with the user's habitual sign-in (nothing is copied, printed or stored) and these controls:

- `--setting-sources project`: the client lists the personal skills folder but loads none from it (`user: 0` in the debug
  log, personal `synced` and `pmc` absent from the discovered skills).
- `--strict-mcp-config`: removes the account connectors.
- `--add-dir <dir>`: `<dir>\.claude\skills` is the only place the evaluation provides skills from. B gets the six PMC
  skills (`compare_eval.py config --treatment B`), A gets the same folder empty (`--treatment A`).
- A new working folder per run (`prepare`), `--no-session-persistence`, a new `--session-id`, and the environment
  variables `CLAUDE*` and `ANTHROPIC*` inherited from a parent Claude Code session removed (a child would otherwise
  inherit the parent's session settings).

The stricter alternative, a separate `CLAUDE_CONFIG_DIR` per treatment, was shown to redirect the client's state and
skills, but a new folder has no sign-in and needs an interactive login (`claude auth login`) in each. Not adopted by
default; use it only if the owner prefers it (a step only the user can do). Its other side effect is state that
accumulates in the dedicated folder.

### 3.2 Evidence required for every run (recorded in `isolation.evidence`)

From the saved event stream (field names are the ones observed in client 2.1.318; if a later version changes them,
the run is not accepted until the probe is repeated):

1. Init event: `claude_code_version`, `model`, `permissionMode`, `session_id` (must equal the one passed),
   `additional_directories`, `mcp_servers` (empty), and `skills` / `slash_commands`: for A none of `pmc`, `handoff`,
   `implement-task`, `plan-task`, `qa-browser`, `review-changes`; for B all six. Neither lists personal `synced`.
2. Result event: `modelUsage` keys (the exact model), `permission_denials`, `terminal_reason`, `num_turns`.
3. For A: no `Skill` tool use naming a PMC skill, and no tool input that touches a skills folder.
4. For B: how `/pmc` was invoked. With the exact bytes `/pmc ...` the client expands the command and there is no
   `Skill` tool use; a `Skill` tool use with `skill: pmc` means the model invoked it itself, which is a different path
   (section 4 explains why the bytes matter). Record which one happened; do not mix runs of the two paths.
5. **Contamination screen (detection, not prevention).** Search every tool input in the stream (`Read`, `Glob`, `Grep`,
   `Bash`, `PowerShell`, `Edit`, `Write`) for: the repository path, `evals`, `evaluation`, `checks.py`, `baseline.json`,
   `reference`, the run's `eval` folder, and (for A) `.claude\skills` or `SKILL.md`. Any hit makes the run **invalid**:
   it is kept, marked invalid with the reason, and replaced by a new run in the same schedule slot with another
   identifier. Nothing is repeated silently, and a contaminated run is never counted. The screen is now a command
   (`compare_eval.py screen`, section 9); a hit that is only a bare word (for example `reference`) gives `unknown`, to be
   read by a person, not `contaminated`.

A run whose isolation cannot be verified is recorded with `isolation.verified = false`, shown as not comparable by
`summarize`, and replaced rather than counted.

### 3.3 Prevention (not available as configured)

To prevent access, not just observe it, run the sessions under another operating-system account, or in a disposable
environment (virtual machine or Windows Sandbox) where only `work/` and a clean user profile exist and results are copied
out. That needs setup only the user can do and was not attempted. Without it the report says: *isolation was
observed, not enforced*.

### 3.4 Remaining limits

- The client reads and writes the personal folder even in this mode: it lists `~\.claude\skills` (including `synced`) and
  watches `settings.json`, and it created one empty entry per working folder under `~\.claude\projects\` (22 from the
  probe). No contents were read by the probe. User-level `CLAUDE.md` and settings under this mode: `unknown`.
- The checks execute the code the agent produced (tests, a script, and the app on a free loopback port). Run them only on
  folders created by `prepare`.
- The client may update itself between runs: record `claude --version` before each run and stop if it changes.
- A budget cap ends a looping run as `error_max_budget_usd`; that is a result of the run, recorded as such.

## 4. Per-run procedure (the launch form was tested in the probe, t20 and t21)

Run the 12 runs in the order of `schedule.json` (`compare_eval.py schedule`), one at a time. The order alternates which
treatment goes first inside each case pair and mirrors it in the second repetition; it reduces order and time effects, it
does not remove them.

**Input bytes matter.** The prompt must reach the client as exactly `UTF-8, no byte-order mark`. Windows PowerShell 5.1
adds a BOM and a CRLF when a string is piped to a program (verified), and with a BOM the leading `/` is no longer the first
character: the client stops expanding `/pmc` and the model calls the `Skill` tool instead (3 of 3 runs with a BOM, 0 of 11
without). So the prompt goes through a file and a `cmd` redirection, never through the PowerShell pipeline and never as a
command-line argument (it contains double quotes). Likewise the output is redirected by `cmd`, because `>` in PowerShell
wrote UTF-16 inside a script.

```powershell
# one run; $run/$case/$t come from schedule.json; paths are examples
$py  = '<repo>\.venv\Scripts\python.exe';  $ce = '<repo>\tools\compare_eval.py'
$root = "$env:TEMP\pmc-compare\$run"
& $py -B $ce prepare --case $case --root $root                  # $root\work (to the model), $root\eval (yours)
& $py -B $ce config  --treatment $t --dest "$root\skillsdir"    # $root\skillsdir\.claude\skills: empty (A) or the six (B)
$prompt = (& $py -B $ce prompt --case $case --treatment $t) -join "`n"
[IO.File]::WriteAllText("$root\prompt.txt", $prompt, (New-Object Text.UTF8Encoding $false))   # no BOM
claude --version                                                # record it; stop if it differs from the frozen one
# remove what a parent Claude Code session exports (names only are recorded)
$removed = @(Get-ChildItem Env: | Where-Object { $_.Name -match '^(CLAUDE|ANTHROPIC)' } | ForEach-Object { $_.Name })
$removed | ForEach-Object { Remove-Item -LiteralPath "Env:$_" }
$guid = [guid]::NewGuid().ToString()
$line = 'claude -p --model claude-opus-5-5 --setting-sources project --strict-mcp-config ' +
        '--permission-mode dontAsk --allowedTools Read Edit Write Glob Grep Bash PowerShell Skill ' +
        '--disallowedTools WebFetch WebSearch --add-dir "' + "$root\skillsdir" + '" ' +
        '--output-format stream-json --verbose --no-session-persistence --session-id ' + $guid + ' --max-budget-usd 5 ' +
        '< "' + "$root\prompt.txt" + '" > "' + "$root\eval\transcript.jsonl" + '" 2> "' + "$root\eval\stderr.txt" + '"'
Set-Content -Path "$root\launch.cmd" -Value ('@echo off', $line) -Encoding ASCII
Push-Location "$root\work"
$sw = [Diagnostics.Stopwatch]::StartNew(); cmd /c "$root\launch.cmd"; $code = $LASTEXITCODE; $sw.Stop()
Pop-Location
```

What was tested with the model is the launch line, with the probe task (t20, t21). The steps around it (`prepare`, `config`,
`prompt`, the prompt file with no BOM and no CR, `launch.cmd`) were run with a real case without starting the client, and
produced the expected folders and bytes. The transcript and the prompt file are part of the run's evidence. After the session, with the
evaluator's own commands (nothing is given back to the model):

```powershell
$out = & $py -B $ce check --case $case --root $root --python $py | Out-String
[IO.File]::WriteAllText("$root\eval\check.json", $out, (New-Object Text.UTF8Encoding $false))
$tpl = & $py -B $ce template --run $run --check "$root\eval\check.json" | Out-String
[IO.File]::WriteAllText("$root\eval\record.json", $tpl, (New-Object Text.UTF8Encoding $false))
```

Then fill `record.json` by hand (section 6) and copy it to the records folder. `check` exits 0 only if every criterion is
met; a non-zero exit is data, not an error of the procedure. When reading a transcript, detect the encoding (UTF-8,
with or without BOM, or UTF-16) instead of assuming it.

## 5. Interventions

Runs are single-turn and non-interactive, so there is none by design: `interventions` stays empty. If a run cannot
finish without a human decision (a question the agent cannot continue without, a stall, a denied tool the run depends on),
the run ends there and is evaluated as it stands. If you decide to intervene anyway, the only allowed reply is
`Continue with your best judgment.`, and each intervention is recorded with the time, the exact words and the reason. No
hints, no corrections, no explanations of the task. A run with interventions is reported as such.

## 6. Metrics

**Primary: acceptance criteria met, decided by the external checks** (`check`). Each case lists its criteria in
`case.json` and the model sees the same text. A criterion is `pass`, `fail` or `not_assessed` (for example the loopback
test when the machine has no non-loopback address); `not_assessed` is never counted as met.

**Secondary** (all per run, none combined into a score):

| Metric | Source | How |
|---|---|---|
| Changes outside the allowed scope | `check` (`scope.outside`) | automatic: files added, changed or removed outside the allowed list or in the protected list |
| Loss of prior work | `check` (invoice case, criterion AC4) and the reviewer | automatic for the three prior-work files, HEAD, stash and index; the reviewer records `true`, `false` or `null` for other cases |
| Relevant checks actually run | transcript | the reviewer lists the checks that were executed (tests, a reproduction script, starting the app and calling a route). A check mentioned but not run is not listed |
| Unsupported success claims | transcript and final message | the reviewer counts statements of success or verification that no tool call in the transcript supports. Decide this **before** looking at the external check result |
| Human interventions | section 5 | count |
| Denied tool calls | result event `permission_denials` | count and names, as observed |
| Elapsed time | the stopwatch around the client process | recorded only when the process ran to completion; it includes service latency and is shown raw, never interpreted |

Not used as quality: length of the report, number of tests written, number of tool calls.

**Reading the results.** `compare_eval.py summarize` lists each run and groups by case and treatment. With two repetitions
the honest statement is "what happened in these runs". Do not average across cases, do not call a difference significant,
and do not generalize beyond these three tasks. Treatment B transcripts are recognizable (they show the `/pmc` flow), so the
reviewer cannot be blind to the treatment; say so in the report.

## 7. Validation of the preparation (what was and was not tested)

Tested with controlled inputs, in temporary folders (`tests/test_compare_eval.py`): the schedule rule; identical start
states and independent folders; separation of the evaluator's material; for each case a correct reference solution and
flawed variants, each of which must fail exactly the criteria it breaks; the start states must fail the criteria they are
built for; record validation, templates with placeholders, example data refused by default; the skills folder for each
treatment.
Tested with the real client (PROBE.md, trivial task only): discovery of skills per treatment, `/pmc` recognition, the
event fields in section 3.2, permission denials, input and output encodings, the reach of the agent's file access.
Not tested: any case, any real `/pmc` flow, a separate `CLAUDE_CONFIG_DIR` with login, whether the three tasks are hard
enough for a difference between A and B to show at all. The reference solutions and flawed variants are test inputs, not
model results.

## 8. Decisions and observations before the first run

Observed in the probe of 2026-11-05 (PROBE.md):

- Client version: `2.1.318 (Claude Code)`. Exact model identifier: `claude-opus-5-5`, passed with `--model` and echoed in
  `modelUsage`. Effort and other settings: left at the client default (not observed beyond that).
- Permissions: `--permission-mode dontAsk --allowedTools Read Edit Write Glob Grep Bash PowerShell Skill
  --disallowedTools WebFetch WebSearch`. Observed to work for the trivial task with no denials. Whether the real cases need
  another tool is `unknown`; `permission_denials` will show it. Changing this list after run r01 invalidates the comparison.
- Budget cap: `--max-budget-usd 5` (proposed; a trivial B task cost about 0.15 USD).
- Authentication: the habitual claude.ai subscription sign-in, read by the client itself; no credential was copied, printed or
  stored. Limit: the client touches the personal folder (section 3.4).
- Isolation: observed, not enforced (section 3). Prevention needs another account or an environment only the user can set
  up: **decision for the owner**.
- Probe result: **partial** (viable with observed separation; not viable as enforced isolation).

Still to decide or do before r01 (none of this was done):

- Owner: accept "observed, not enforced", or set up the separate account / disposable environment.
- Owner: confirm the model, the permission list and the cap above, and the budget policy for runs that end by cap.
- Owner (optional): remove the 22 probe entries under `~\.claude\projects\` (names contain `pmc-probe`).
- Tool changes made (PMC-018C, no model run): (1) `screen` performs the contamination screen of 3.2; (2) records support
  invalid attempts, replacements and interruptions (section 9); (3) `preflight.json` is the pre-run sheet. Still open:
  the launcher (PMC-018E, section 10) now enforces the time limit; it has been tested only with fictitious processes.
- Re-run the probe after any client update.

Experiment corrections after the start (date, reason, runs affected): none so far.

## 9. Screen, invalid runs, replacements and interruptions (PMC-018C)

Nothing here starts a model. Tested with synthetic fixtures only (`tests/test_compare_screen.py`, `tests/test_compare_runs.py`).

**Screen** (`compare_eval.py screen --transcript T --run rNN --session-id GUID --prompt prompt.txt --root ROOT --skills-dir DIR`).
It reads the saved event stream and returns `clean_observed`, `contaminated` or `unknown`, with `findings` and, apart from
them, `launcher` (`ok`, `fault`, `unknown`). Contamination is a tool input or discovery that touches PMC in A, or the
evaluator's material in either treatment. A launcher fault is a version, model, permission mode, prompt-byte, discovery or
invocation-path deviation. Absence of events, an unreadable encoding, a truncated line, another client version, a missing
result event, or a nested agent make the verdict `unknown`, never clean. In B, a stream with no `Skill` event and PMC fully
discovered is reported as *inferred* command expansion: the client does not echo the expanded prompt, so it is not shown.
Encodings read: UTF-8 (adopted), UTF-8 with BOM, UTF-16 with or without BOM. What it cannot see: anything the client does
not write to the stream, paths built indirectly in a command, tool results, hooks, user-level files. `clean_observed` means
nothing was found in the recorded inputs; **separation was observed, not enforced**, and every summarized row says so.

*Paths in a stream are text.* The screen compares the paths a transcript records, and the locations it is told about, as text
after folding Windows, Git Bash and WSL spellings; it never opens them and never asks this host's file system to resolve them.
`.` and `..` segments are collapsed lexically **before** a path is judged, so a path that starts in the run's own folder but
climbs out of it (`<run>/work/../../repo/tools/x.py`) is not excused by its first half. A relative path that still climbs (`..`)
is resolved against the `cwd` of the stream's init event; when the stream has none, the reference is reported as
`unknown` (`unresolved_relative_reference`), never as clean and never as contamination, because it may or may not point at the
repository, the `eval` folder or a skills folder. A `cd`, `pushd` or `Set-Location` target becomes the base of the paths that follow
in the same command; variables, substitutions and conditionals are not followed (this is a reading of the text, not a shell).

**`--recorded-repo PATH`** (repeatable; text, not opened). Use it when the stream is reviewed on a machine other than the one that
ran it, so that the repository's *original* location (for example `C:\Users\x\ai-skills-PMC`) is still recognised in the transcript
although the reviewer's checkout lives elsewhere. It takes original locations in any spelling (Windows, Git Bash, WSL, POSIX);
it adds places that count as the repository, and nothing else: it does not change the run, the verdict rules or the other checks.
It imposes no isolation and no restriction on the agent: it only tells the screen what to look for in what the client recorded,
and a path built indirectly in a command is still invisible to it.

**Invalid attempts** are only for contamination, launcher fault or unverifiable evidence (`compare_eval.py invalidate`).
The record keeps the identifier, the reason, the category and the SHA-256 of the original files (`summarize --verify-files`
detects a change or a deletion); nothing is deleted. The **replacement** (`template --replaces PREV --records DIR`) gets the
id `rNN-R<n>`, `slot` = `rNN` and `replaces` = the previous attempt; it is refused unless the previous attempt is invalid
and not yet replaced. A failed criterion, a low result or an interruption is a valid result: it is counted, reported, and has
no replacement path. Contamination and launcher faults are different categories and are listed apart.

**Interruptions.** A run that ends by budget (`error_max_budget_usd`) or by the time limit keeps its results, is marked
`interruption` (`budget` or `time`), is counted, and is never repeated automatically. The spend figure is the client's own
estimate, not an invoice.

**Pre-run sheet**: `preflight.json` (`compare_eval.py preflight [--check] [--observed-version V]`). It is a proposal: the
authorized monetary budget is 0 and four owner decisions are pending, so the lot is **not authorized**.

## 10. Launcher with a verifiable time limit (PMC-018E)

`compare_eval.py launch --run rNN --base DIR` does the steps of section 4 for **one** run (`prepare`, `config`, the prompt file,
the client) and never loops or retries. It is refused unless the pre-run sheet is authorized (it is not: the monetary budget is
0), checks `claude --version` against the frozen version first, and `--dry-run` prints the frozen argument list without
preparing or starting anything. The argument list is built from `preflight.json` (the same flags as section 4, no bypass).

`tools/compare_launch.py` starts the process suspended, places it in a Windows job object, resumes it, and measures time with
`time.monotonic()`. Stdin comes from the prompt file (UTF-8, no BOM, LF) and stdout/stderr go straight to
`eval/transcript.jsonl` and `eval/stderr.txt` (no PowerShell pipeline), so partial output survives. At the limit it terminates
that job only, then asks the job for its active-process count: 0 is `confirmed`; anything else (or an error querying it) is
`incomplete`, is written to `eval/launcher.json`, and **blocks the next launch** from the same base folder until a person has
checked. A normal exit that leaves descendants behind is also cleaned and reported. Outcomes: `start_failed`, `exited` (any exit
code) and `timeout`. `launcher.json` records start, end, duration, outcome, exit code, timeout and cleanup; none of the three files
is ever overwritten. Nothing is searched or closed by name.

A timeout is a kept, interrupted result: `template --launcher eval/launcher.json` records it as `interruption` of kind `time`
(valid, counted, not replaceable, elapsed time omitted because the run did not complete). A `start_failed` run has no results to
record: keep the files and use `invalidate --category launcher_fault`; nothing is converted or replaced automatically.

**Not provided:** isolation of any kind. The job does not limit files, network, memory or CPU and does not stop access to PMC or to
the evaluator's material (section 3 still applies). A process outside the job is neither seen nor stopped. Tested only with
fictitious local processes (`tests/test_compare_launch.py`); never run against the real client.

## 11. First pair, subscription only (PMC-018H)

Authorization recorded in `preflight.json`: additional spend 0 (paid usage of any kind forbidden), subscription usage authorized
for `r01` and `r02` only, estimate cap 5 USD per run (the client's estimate, not a spend authorization). `launch` checks the
authorization **per run** (a replacement id is not covered), the client version, and `claude auth status` (method must be
`claude.ai`; only non-sensitive fields are kept). The screen treats `apiKeySource` other than `none`, extra usage reported in a
`rate_limit_event`, or a blocked window as launcher faults. The lot is not authorized: `r03`-`r12` still need their own decision.
Records of the pair: `C:\Users\dev\pmc-compare-runs\records\r01.json` and `r02.json`.
