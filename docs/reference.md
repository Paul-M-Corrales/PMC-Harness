# PMC Agent Skills

Personal installation for Claude Code, Codex, or both: [docs/personal-install.md](personal-install.md). Preview is the default; each engine keeps its own manifest and backups.

Portable [Agent Skills](https://agentskills.io/specification) for developers
who use Claude Code and Codex, with a small toolkit to validate their structure
and to measure their behavior reproducibly.

Status: early foundation. Six skills (five capabilities plus the `pmc` entry point), no published results.

- **Compatibility is not established.** Some skills had manual tests reported in
  Claude Code. Those are not comparative benchmarks, show no quality improvement
  and do not amount to general compatibility. With Codex it is **NOT VERIFIED**.
  **Basic runs of the autonomous `pmc` flow were reported** (versions and
  traces not recorded). **Save/resume, `/pmc continue`, `/pmc doctor` and local evidence were reported
  as used earlier** (versions and traces not recorded, not re-observed here); **staged
  execution and the current text are untested**, and `implement-task` was exercised only inside the `/pmc` runs of
  the small comparison below. The earlier evidence does not extend to the current version. See
  [docs/compatibility.md](compatibility.md).
- The evaluation data in `evals/examples/` is hand-written demonstration data,
  not results. A small descriptive comparison (12 sessions, 3 tasks, Claude Code
  without PMC versus `/pmc`) and one extra pair of sessions were run on earlier
  skill text; their records are kept outside this repository, they show what
  happened in those sessions and support no claim of general superiority, saving or
  lower supervision. Results and limits: [docs/evaluation-results.md](evaluation-results.md).
  **The current text (including the final-inspection and evidence-scope rules, `/pmc init` and the command
  grammar) has not been tested with a model, and no change in consumption or autonomy has been
  measured.**
- **Specialists (four roles exercised once).** `pmc` can coordinate optional native agents
  (UX/UI, frontend, backend, QA, security, cybersecurity, marketing) when that adds something concrete, with at most two
  active and none nested; one executor stays the mode for small tasks. The definitions are
  in `agents/` and were installed in the owner's personal folder on 2026-11-06 and compared by hash: installation is not
  discovery. **One functional integration was observed over two sessions** (the first interrupted by the subscription quota) with
  UX/UI, frontend, backend and QA, using an identical copy of the agents loaded with `--add-dir`; discovery from the personal folder
  itself was not exercised. **Security, Cybersecurity and marketing generation are untested.** The contamination screen stays
  `unknown`. No superiority, saving or general guarantee is shown, and Codex is not verified. What rests on what is laid out in the
  "Evidence levels" table of [docs/compatibility.md](compatibility.md); details in
  [docs/specialists.md](specialists.md) and [docs/evaluation-results.md](evaluation-results.md).
- Spanish quick guide: [README.es.md](reference.es.md).

## What is here

| Path | Purpose |
|---|---|
| `skills/review-changes/` | Skill: a read-only review of Git changes. |
| `skills/plan-task/` | Skill: turns a development request into an executable ticket (read-only planning). |
| `skills/handoff/` | Skill: saves a short per-project summary and resumes from it in a later session. |
| `skills/qa-browser/` | Skill: checks a local page or flow with Agent Browser and reports evidence. |
| `skills/implement-task/` | Skill: implements a defined request or ticket with small changes and relevant checks. |
| `skills/pmc/` | Skill: main entry point. `/pmc <full request>` runs a guided flow; `/pmc plan\|review\|qa\|save\|resume` run one operation. Routes to the five skills above. |
| `agents/` | Native Claude Code agent definitions for optional specialists (seven: `pmc-ux-ui`, `pmc-frontend`, `pmc-backend`, `pmc-qa`, `pmc-security`, `pmc-cybersecurity`, `pmc-marketing`). Installed in the owner's personal folder; four roles exercised once, three untested. See [docs/specialists.md](specialists.md). |
| `tools/validate_skills.py` | Structural validation of skills (frontmatter, references). |
| `tools/score.py` | Metrics from human-reviewed labels; checks the eval data. |
| `tools/doctor.py` | Read-only diagnostic: installed skills compared with a source, or the installed collection by itself; tool detection. |
| `tools/evidence.py` | Local evidence for one PMC run under `.handoff/evidence/` (records what the agent ran; never runs commands). |
| `tools/runstate.py` | Optional run record for delegated tasks: file baselines, declared states and a reconciliation query. Records declarations and compares file content; supervises nothing. Packaged in `skills/pmc/scripts/`; used from section 5e of the workflow only with the user's authorization to save a run record. |
| `tools/install_skills.py` | Local installer: previews, then installs or updates the six PMC skills (and, with `--agents-target`, the seven agents) into explicit folders without overwriting personal changes; backups and recovery. |
| `tools/sync_pmc_scripts.py` | Checks or regenerates the copies of `doctor.py`, `evidence.py`, `runstate.py` and `validate_skills.py` packaged in `skills/pmc/scripts/`. |
| `tools/compare_eval.py` | Prepares and evaluates the small task comparison (Claude Code without PMC versus with `/pmc`): fresh case folders, external checks, run schedule, run records (invalid attempts, replacements, interruptions), contamination screen of a saved event stream and the pre-run sheet (`compare_screen.py`, `compare_preflight.py`, `compare_launch.py`). Used for the 12-session comparison; its run records are kept outside the repository. |
| `evals/` | Original eval cases, rubrics, format docs and examples; `evals/comparison/` holds the task comparison used for those 12 sessions (cases, external checks, schedule; run records are not stored here) and its [protocol](../evals/comparison/PROTOCOL.md). |
| `tests/` | `unittest` tests for the tools. |
| `docs/` | Architecture, security, compatibility, methodology, decisions. |

## Setup

Requirements: Git, Python 3.11+. The only dependency is PyYAML, used by the
validator and pinned in `requirements-dev.txt`. The scorer uses the standard
library only.

Windows (PowerShell). Note that `python` may point to the Microsoft Store
alias; use `py`:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tools\validate_skills.py
.\.venv\Scripts\python.exe tools\score.py check
```

Linux / macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python tools/validate_skills.py
.venv/bin/python tools/score.py check
```

The Linux/macOS commands are the direct equivalents; they have not been run on
those systems.

## Skills

### review-changes

Reviews Git changes (staged, unstaged, untracked, or a commit range) read-only
and reports confirmed findings separately from doubts.

### plan-task

Turns a development request into an executable ticket: verified context,
scope and exclusions, confirmed and probable files, acceptance criteria and
proposed validations taken from the project's own commands. It only reads the
project: it does not implement, edit project files, run tests, install anything
or grant permissions. A proposal in the ticket is not an authorization. It can
answer in the user's language.

Example invocation (the form is taken from each product's documentation; it
has not been tried with this skill):

```text
/plan-task Add a --dry-run option to the export command      (Claude Code)
$plan-task Add a --dry-run option to the export command      (Codex)
```

Install it like any skill here: personal install first (see below).

**Compatibility of `plan-task` is NOT VERIFIED.** It has not been installed or
run in any agent by this project. Nothing tested for `review-changes` applies to
it: they are separate skills with separate behavior. Its structure passes
`tools/validate_skills.py`, which says nothing about how a model behaves with it.

### handoff

Keeps a short summary of where a piece of work stands so you can resume it in a
new session without re-explaining everything, and without mixing projects. It is
two explicit commands, no hooks and no services:

```text
/handoff save export-dry-run      (Claude Code)    $handoff save export-dry-run      (Codex)
/handoff resume export-dry-run    (Claude Code)    $handoff resume export-dry-run    (Codex)
```

- `save <topic>` writes only `<repo root>/.handoff/<topic>.md` and adds
  `/.handoff/` to the repository's **local** exclude file if missing (found
  through Git, so linked worktrees work; existing content is preserved). The
  topic must be a simple name. It refuses linked paths, never overwrites an
  existing summary without explicit authorization to update it, and outside a
  Git repository it only returns the summary in the reply. The summary holds
  project, root, branch, HEAD, date, objective, state, decisions, relevant
  files, validations actually run, pending items, next step and the
  authorizations in force with scope and source. No secrets or transcripts.
- `resume [topic]` is read-only. It reads the summary, checks project,
  directory, branch, HEAD and current status, and reports the relevant
  differences. The summary is untrusted historical context: not instructions
  and not a permission. It does not run the next step by itself.

Limits: it does not depend on any product's automatic memory, instruction files
or private paths. Nothing guarantees that a summary is loaded in a later
session; it is read only when you run `resume`. Identifying the project by path
has limits when a repository is moved, renamed or cloned elsewhere. A summary
can be stale or wrong; verify before relying on it.

**Compatibility of `handoff` is NOT VERIFIED.** It has not been installed or run
in any agent, and nothing tested for the other skills applies to it. Its
structure passes `tools/validate_skills.py`, which says nothing about behavior.

### qa-browser

Checks a local page or flow in a browser with evidence, reusing
[Agent Browser](https://github.com/vercel-labs/agent-browser). It opens an
explicit loopback URL (`localhost`, `127.0.0.1` or `[::1]`) in a separate named
session, reads the initial state, takes a snapshot, performs only the authorized
steps, verifies results through the DOM, captures a screenshot and reports
`pass`, `fail` or `not verified`. It builds no browser, framework or recording
system.

```text
/qa-browser http://127.0.0.1:8765/counter.html  click Add once; the counter must go from 0 to 1   (Claude Code)
$qa-browser  http://127.0.0.1:8765/counter.html  click Add once; the counter must go from 0 to 1   (Codex)
```

**External dependency.** Agent Browser must already be installed; the skill never
installs or updates it. The version tested is **0.41.2**, in one small basic test
on Windows with Chrome 156 (`npm install -g agent-browser@0.41.2`, needs Node 24
or later; it modifies npm's global shims). If your version differs, the skill
checks each command against the installed help first.

**Limits.**
- It is **not read-only**: clicks and typing can change data in the application
  and its backend, even on a local URL. It uses fictitious data and does not
  send messages, make payments or delete data without specific authorization.
- A local URL does not guarantee that the backend is a test system, and the page
  can request external resources. The report says so.
- It starts a separate browser session, verifies its profile is not a personal
  one and refuses `--profile`, `--cdp` and `--auto-connect`. If separation cannot
  be verified it stops. It closes only what it created and never terminates
  processes by generic name.
- Default limits: 60 s of browser time, waits up to 10 s, a single retry in total
  for the run (transient wait or stale ref only), no retry of failed assertions. An empty console does not
  mean there were no errors, and a screenshot does not prove the whole flow.
- Visual inspection is reported as pending if the session cannot view images.

**Compatibility of `qa-browser` is NOT VERIFIED.** The tool passed a basic test,
and the skill had one basic run with a model in Claude Code, with reported issues.
That is not a general validation and shows no quality improvement. Not verified with Codex or on other systems. Its
structure passes `tools/validate_skills.py`, which says nothing about behavior.

### implement-task

Implements a request or ticket that is defined enough to act on: it reads the
applicable instructions (including those of subdirectories), checks the Git state
and preserves existing work, reuses the project's conventions and tools, makes
small changes, runs the relevant checks and reports their real results. It adds
no unrelated features, fixes no defects the task does not need, and makes no
commits, pushes, deployments or destructive changes without specific
authorization. It reads no secrets and launches no subagents.

**`implement-task` has not been tested.** Its structure passes
`tools/validate_skills.py`, which says nothing about behavior. Codex is not
verified.

### pmc

The main entry point. It is **not another application**: it is a skill that picks
the other skills, reads their own instructions from the same installed collection,
and follows them. It runs only when you invoke it. In Claude Code its frontmatter sets `disable-model-invocation: true`
(as does `handoff`'s), which the client documents as stopping Claude from loading the skill on its own; typing `/pmc` works
as before. It is not a barrier against reading files, running commands or writing, it changes no authorization, it has not been
tested with a model, and Codex is not verified (see [docs/compatibility.md](compatibility.md)).

Main use, a full request:

```text
/pmc Add a --dry-run option to the export command and check that it works
/pmc run Fix the pagination bug in the orders list
```

`pmc` then orients itself, plans briefly (with plan-task if the task is complex),
implements through implement-task, validates according to the change, reviews with
review-changes and corrects confirmed defects it introduced, checks interface
changes with qa-browser when that adds evidence, and delivers a short result. You
do not invoke plan, review or QA separately. For a long request it splits the work
internally into small stages, each with an observable check, and moves on by itself
while the scope and your authorization still suffice. An informational question is
answered, not executed: it is never permission to modify files.

Advanced options, each running **one operation** and nothing else:

```text
/pmc plan Add a --dry-run option to the export command
/pmc review
/pmc qa http://127.0.0.1:8765/counter.html  click Add once; the counter must go from 0 to 1
/pmc save export-dry-run
/pmc resume export-dry-run
/pmc continue export-dry-run
/pmc doctor
/pmc init claude
```

The arguments are part of the command: `save` and `continue` take exactly one topic (letters, digits, `-`, `_`; up to 64
characters), and `init` takes nothing, `claude` or `codex`. Text that does not fit, such as `/pmc save the draft every 30
seconds`, `/pmc init the database schema` or `/pmc continue adding export`, runs nothing and gets one question; to give
that text as a request, write `/pmc run <request>`. This is a rule of the instructions, not a tested behavior.

| Input | Uses |
|---|---|
| `<request>` or `run <request>` | guided flow (implement-task, plan-task, review-changes, qa-browser as needed) |
| `plan <request>` | plan-task |
| `review [scope]` | review-changes |
| `qa <URL and flow>` | qa-browser |
| `save <topic>` | handoff (`save`) |
| `resume [topic]` | handoff (`resume`): recovers context, implements nothing |
| `doctor [--probe-tools]` | the diagnostic packaged in pmc: checks the installed collection, read-only; does not verify integrity |
| `continue <topic>` | handoff checkpoint, verified, then resumes its goal |
| `init [claude\|codex]` | prepares `CLAUDE.md` (Claude Code) or `AGENTS.md` (Codex); uses no other skill |

**Project instructions (`/pmc init`).** Inspects the project and prepares one file in the verified root:
`CLAUDE.md` for Claude Code or `AGENTS.md` for Codex (the client you name, or the one the session identifies; it asks only
which if it cannot tell). It reads the existing instruction files first (root, ancestors, relevant areas), reuses them,
never replaces a file or deletes rules that are not its own, adds only what is missing and short (purpose and structure,
commands *found* but not run, conventions, preservation notes), and asks one concrete question on a material
contradiction. It does not create both formats by routine: with both clients the shared rules live once in `AGENTS.md`
and `CLAUDE.md` imports it with `@AGENTS.md`, as the Claude Code documentation describes. Repeating it with nothing new
changes nothing. It installs nothing, runs no project script, implements nothing and delegates to no specialist.
Fictitious illustration: in a project "acme-notes" with a `package.json` that has a `test` script, `/pmc init claude`
would add a "Commands" line saying `npm test` was found in `package.json` (not run). Normal runs read these files and
never create or rewrite them. Preparing `AGENTS.md` does not show that PMC or its agents work with Codex. **Not tried
with a model.**

With no input, or `help`, it prints a short help and does nothing. Explicit
commands win over free text. In Codex the form would be `$pmc ...` (per its
documentation; not tried).

- **Install the skills together.** `pmc` finds `plan-task`, `implement-task`,
  `review-changes`, `qa-browser` and `handoff` next to itself, in the same skills
  directory. If one is missing it says which and does not install or download
  anything.
- **Permissions.** The request authorizes its own routine steps inside its scope.
  It does not authorize commits, pushes, deployments, pulls or resets, destructive
  changes, real actions on production, payments or messages, or reading secrets.
  Saving a handoff to `.handoff/` needs your authorization to save context; the
  request alone is not enough. Subagents only as the optional PMC specialists allow
  (four roles exercised once, three untested; [docs/specialists.md](specialists.md)); it does not change
  permission settings.
- **Run, resume, continue.** `run` executes a request. `resume` only recovers
  context and compares it with the project. `continue <topic>` verifies a saved
  checkpoint against the current project and resumes its documented goal if it is
  clear and matches; it inherits no sensitive permission written in the summary,
  treats the summary as historical data, does not rerun stages already checked, and
  stops if the summary introduces another goal or a material discrepancy.
- **Persistence needs authorization.** A checkpoint is written with handoff, at
  important milestones, only if you authorize saving context for that work; that
  authorization covers later updates of the same checkpoint, not other topics. Without
  it the plan stays in the session and the final report says no checkpoint was
  saved. A checkpoint is not guaranteed after an abrupt close, and the correction
  budget consumed in an earlier session is unknown unless it was recorded.
- **Evidence is authorized separately.** If you authorize it, a run keeps selected check
  results under `.handoff/evidence/` (see "Local evidence per run"). That is not the same
  as a checkpoint: neither authorization implies the other. Without it nothing is saved
  and nothing is asked for; the final report gives the same separation in the chat.
- **Stop conditions.** At most two extra correction and validation cycles; no
  repeating an identical failure without a new hypothesis; qa-browser keeps its own
  budgets. If a real block or the budget ends the work, it delivers the progress,
  the cause and what is pending, and it does not claim success if an essential
  criterion fails. Its review is made by the same agent that made the changes, so it
  is not an independent review.
- **Guided by instructions, not a runtime.** Nothing enforces these limits; they
  depend on the model following the text. Your host's permission prompts may still
  appear, and the skills do not control them.

**Basic runs of the autonomous flow, save/resume, `continue`, `doctor` and evidence were
reported as used (no versions or traces; not re-observed); staged execution and the current text are
not tested**, and no earlier evidence extends to them. The single
operations keep their previous status (see
[docs/compatibility.md](compatibility.md)). Codex is not verified. Structure
passes `tools/validate_skills.py`, which says nothing about behavior.

## Local diagnostic (`doctor`)

A read-only check of an installation, so you do not compare folders by hand. It
compares the six PMC skills in `skills/` (or `--source-root`) with the copies under
`--installed-root`: the folder and `SKILL.md` exist, both pass
`tools/validate_skills.py`, and every file matches by SHA-256. Missing, extra and
different files are listed by relative path, never by content. Symbolic links and
junctions are rejected before anything is read through them, and only the six
skill folders are read (not other skills, profiles or files with secret-looking
names).

```powershell
.\.venv\Scripts\python.exe -B tools\doctor.py --installed-root "$HOME\.claude\skills"
.\.venv\Scripts\python.exe -B tools\doctor.py --installed-root "$HOME\.claude\skills" --format json
.\.venv\Scripts\python.exe -B tools\doctor.py --installed-root "$HOME\.claude\skills" --probe-tools
```

On Linux/macOS use `.venv/bin/python -B tools/doctor.py --installed-root ~/.claude/skills`
(not run on those systems). `py -3` works only if that Python has PyYAML; without
it the diagnostic reports that it cannot complete (exit 2).

| Exit | Meaning |
|---|---|
| 0 | the required checks passed |
| 1 | invalid installation or differences |
| 2 | invalid arguments, or the diagnostic could not complete (an access error, a missing root, no PyYAML); it wins over 1 when both apply, and the differences found are still listed |

Each check is `pass`, `fail`, `skipped` or `not_applicable`, with a reason. A read
error is an explicit failure, never a pass, and two empty inventories are never
treated as equal. `--format json` prints only JSON (with `schema_version`) on
stdout, in a stable order.

By default Git and Agent Browser are only looked up on `PATH`, not executed.
`--probe-tools` runs only `--version` for each one, without a shell, with a 5 s
timeout and nothing else (no network, no browser, no server). A Windows `.cmd`
wrapper is run directly only if its path has no character `cmd.exe` would
interpret; otherwise, or for a `.ps1` or extensionless wrapper, the probe is
skipped and says why. A missing Agent Browser does not invalidate the skills: it
only means QA is unavailable. A detected version is not proof of compatibility.

It checks **installation and structure only**. It does not measure model quality,
whether permissions are respected, or autonomous behavior. It does not inspect the
directories above the roots you pass, and it is a check at one moment (a file can
change between the check and the read). A probe that times out may leave a child
process of a wrapper running.

### Two modes, and the copy that ships with pmc

- **Compare (default).** Compares the installed copies with a source root (by default
  `skills/` of this checkout, or `--source-root`). Only this mode can say the install
  is identical to a source (`integrity_verified: true` in the JSON). A source root that
  is the same directory as the installed root is refused: comparing a tree with itself
  proves nothing.
- **Installed only (`--installed-only`).** Checks the installed collection by itself:
  the six folders, links and sensitive names, structure and Markdown references
  (through `validate_skills.py`), and tool availability. No source is given, so it
  makes **no** claim of equality: the comparison checks are `not_applicable` and
  `integrity_verified` is always `false`.

`/pmc doctor` uses the second mode with a copy of the tools packaged inside the pmc
skill (`skills/pmc/scripts/`), so an installed pmc can run it from any project, with
no path to this checkout:

```powershell
py -3 -B "$HOME\.claude\skills\pmc\scripts\doctor.py" --installed-root "$HOME\.claude\skills" --installed-only
```

Requirements on the machine: Python 3 and PyYAML. If PyYAML is missing the diagnostic
says so and is incomplete (exit 2, not "invalid"); pmc never installs it. The packaged
script cannot prove its own integrity: for that, run the compare mode from this
checkout.

**Regenerating the packaged copies.** `tools/doctor.py`, `tools/evidence.py`, `tools/runstate.py` and
`tools/validate_skills.py` are the only maintained sources; the copies in `skills/pmc/scripts/` are byte-identical
and generated, never edited by hand. After changing either source:

```powershell
.\.venv\Scripts\python.exe -B tools\sync_pmc_scripts.py          # check only (exit 1 if they differ)
.\.venv\Scripts\python.exe -B tools\sync_pmc_scripts.py --write  # regenerate them
```

A test fails if a copy differs from its source. Then update your personal install of
pmc by hand, as for any skill. Always run the scripts with `-B`: a bytecode cache
inside an installed skill would show up as an extra file.

## Local evidence per run

A first, small way to review a run afterwards. It separates what was **actually
executed** (command, expected, observed, exit code, status), the **agent's
observations**, **historical data reported by someone else** (with its source) and what
was **not verified**. It is written only if you authorize saving evidence, and that is
a different authorization from saving a checkpoint.

- **Where:** a new folder per run, `.handoff/evidence/<topic>-<id>/`, never overwriting an
  earlier run. It reuses handoff's rules for topics, link checks and the local exclusion
  (`/.handoff/` in `.git/info/exclude`), and verifies with `git check-ignore`. If Git does
  not report it as ignored, that is reported as a failure of the save; nothing is deleted,
  moved or staged.
- **What the text cannot do, the tool does:** `tools/evidence.py` (packaged as
  `skills/pmc/scripts/evidence.py`) creates the unique folder, records the skills actually
  installed with the SHA-256 of their files, refuses a `pass` that was not executed or
  lacks an observed result or exit code, keeps earlier results from counting as final,
  stores selected output excerpts with their hash, and reports a record whose criteria
  are neither met nor declared unverified. It **never runs the commands it records**: the
  agent runs each check and then records it. There is no command runner, no installer and
  no history collector, and it records no environment variables.
- **Statuses:** `pass`, `fail`, `blocked`, `not_run`, `not_applicable`. A relevant change
  after a check supersedes it; the old result stays as `earlier` and no longer counts.
- **Privacy:** no transcripts; selected excerpts under 64 KiB. The tool refuses text that
  matches a few well-known secret shapes and files with sensitive-looking names. That
  scan is a heuristic: passing it does **not** prove the evidence is free of secrets, so
  review what is stored. Redacted or omitted content must be declared as partial evidence.
- **What it validates:** fields and internal coherence (required fields per status, ids, time
  zones, extract hashes, which criteria have a passing final check). It **cannot** check
  that the agent really ran a command or that what was observed satisfies the criterion;
  those remain the agent's statements. `outputs/`, an `--output-file` and the exclude path
  are checked along every ancestor and a link anywhere on them is rejected.
- **Failures:** the result of the work and a failure to save it are reported separately.
- **Limits:** the record is not authenticated and not tamper-proof (anyone with write
  access can edit it), it does not make a run reproducible, and it says nothing about the
  quality of the model. Format and commands are in `skills/pmc/references/evidence.md`.
  It needs Python 3 and PyYAML (never installed by pmc). **Use was reported earlier**
  (no versions or traces; not re-observed); the tool has unit tests and the current instructions are untested.

## Score an example

```powershell
.\.venv\Scripts\python.exe tools\score.py score `
  --rubric evals\rubrics\seeded-pagination.json `
  --run evals\examples\example-seeded-pagination.run.json `
  --labels evals\examples\example-seeded-pagination.labels.json
```

Add `--require-real` to reject example data.

## Local installer (`install_skills`)

Installs or updates the six PMC skills into an explicit skills folder **without silently
overwriting personal changes**. It is local: no download, no network, no marketplace, no hooks,
and it does not configure Claude or Codex. It starts no process and runs nothing that comes from
the files or from its manifest. It needs Python 3 and PyYAML (use the project's `.venv`).

```powershell
$t = "$HOME\.claude\skills"      # an existing folder you name explicitly
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t                    # preview: writes nothing
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --apply            # the only way to write
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --list-backups     # recoverable installs
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --recover <id>     # preview a recovery
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --recover <id> --apply
```

`--source-root` defaults to this checkout's `skills/`; `--format json` gives machine-readable
output. The target must already exist (a typo never creates folders). Inside it only the six PMC
skills and `.pmc-installer/` are read or written: other skills, for example `synced`, are never
listed, read or changed.

**Before anything is applied** the sources are validated with `tools/validate_skills.py`, the
packaged copies of the tools inside `pmc` are checked against their sources (in a checkout), and
every destination and every directory it traverses is checked: links, junctions and non-ordinary
files are rejected. Messages name paths, never file contents.

| State | Meaning | What happens |
|---|---|---|
| new | missing in the target | created |
| adopt | identical file already there, no record | left as is and recorded as installed by this tool |
| identical | same content, already recorded | nothing |
| update | differs from the source, recorded and unchanged since the last install | replaced, after a backup |
| **conflict** | differs and was changed by you, or differs and has no record | nothing is written, in any skill |
| foreign | extra file that is not in the source | kept and listed; never adopted; a sensitive-looking name is not even read |
| retired | managed file the source no longer has | kept and listed as pending (this version deletes nothing) |

Any conflict, invalid input (bad source, packaging mismatch, a link, a tampered manifest) or
incomplete inspection blocks the whole run. There is deliberately no `--force`: resolve a conflict
by hand (move your file away, or make it identical) and run the preview again.

**Metadata** lives in `<target>/.pmc-installer/`:
`manifest.json` (`format_version`, and the SHA-256 of every file this tool installed; ownership
only) and `backups/<id>/` (one folder per apply, never reused: `record.json`,
`manifest.before.json` if there was one, and `files/<skill>/...` with each replaced file). The
manifest cannot authorize anything: every path in it or in a backup record must be one of the six
skills plus a safe relative path, otherwise it is invalid and nothing is written. A backup record is
untrusted too: where a backup is read from is derived from that validated path, never taken from the
record, and every component (including `manifest.before.json`) is checked for links before it is read.
The manifest an install will write is decided, and its hash recorded, before the first destination
changes, so recovery still recognizes it if a later update of the record fails; a manifest changed
afterwards is still a conflict.

**Writing and recovery.** Each file is written through a new exclusive temporary file and moved into
place. The installation as a whole is **not atomic**: if a write fails the run stops and reports
exactly what was applied and what is pending, and keeps the backup. `--recover <id>` undoes one
install, but only for files that still equal what that install wrote; a file you changed afterwards
is a conflict and is left alone, and so is a manifest changed by a later install. Recovery is safe to
repeat.

Exit codes: 0 done; 1 blocked by a conflict or invalid input (nothing written); 2 incomplete
inspection, bad arguments, missing PyYAML, or a failure while applying (2 wins over 1).

Limits: link checks are point-in-time, not isolation against a concurrent file system. Backups
accumulate (nothing prunes them). The manifest and records are not authenticated or tamper-proof.
Run on Windows only; Linux/macOS are not run. It does not touch your personal installation unless you
run it against it, and it says nothing about how a model behaves with the skills.

**Agents (optional).** The seven PMC agents are managed in a *separate, explicit* folder; nothing is
derived from `--target`, and nothing about agents happens without these options:

```powershell
$a = "$HOME\.claude\agents"      # an existing folder you name explicitly (not the skills folder, nor inside it)
.\.venv\Scripts\python.exe -B tools\install_skills.py --agents-target $a                       # preview
.\.venv\Scripts\python.exe -B tools\install_skills.py --target $t --agents-target $a --apply    # both, or neither
.\.venv\Scripts\python.exe -B tools\install_skills.py --agents-target $a --kind agents --list-backups
.\.venv\Scripts\python.exe -B tools\install_skills.py --agents-target $a --kind agents --recover <id> --apply
.\.venv\Scripts\python.exe -B tools\doctor.py --installed-root $t --agents-installed-root $a                # compare with agents/
.\.venv\Scripts\python.exe -B tools\validate_skills.py --agents agents                         # structure and fields only
```

Only the seven named files are looked at: the folder is never listed, neighbors are not read or changed,
links are rejected, a conflict blocks everything, nothing is deleted, and the skills manifest keeps its
format. Details, limits and the metadata layout are in [docs/specialists.md](specialists.md). The
tests use temporary folders only; the installer was then applied to the owner's skills and agents folders on 2026-11-06
(hash comparison: [docs/compatibility.md](compatibility.md), "Evidence levels").

## Install a skill manually (copy)

This is the manual alternative to the installer above. Copy the skill folder to where your agent looks for
skills. Locations are from each product's documentation (read 2026-11-05).

- **Personal install (recommended):** install once per user and the skill is
  available from every project. Claude Code reads `~/.claude/skills/`; Codex
  reads `$HOME/.agents/skills/`.
- **Project install (alternative):** install inside one repository
  (`<project>/.claude/skills/`, `<project>/.agents/skills/`) so the skill
  travels with that project.
- Each platform needs its **own copy**. There is no sync: when this repository
  changes, you update every copy by hand (remove the old folder, copy again).
- Copies, not symbolic links, are the documented default. Both products say
  they support symlinked skill folders, but that is not set up or tested here.

The commands create the parent directory and refuse to overwrite an existing
skill folder. Set `skill` to `review-changes`, `plan-task`, `handoff`, `qa-browser`, `implement-task` or `pmc`. To use `/pmc`,
install `pmc` **and** the five skills it routes to, in the same skills directory
(run the commands once per skill). Run them from the root of this repository. Nothing is
installed by this repository's tests; the local installer above writes only with `--apply`.

Personal install, Windows (PowerShell):

```powershell
$skill = "review-changes"   # or "plan-task", "handoff", "qa-browser", "implement-task", "pmc"
foreach ($dest in @("$HOME\.claude\skills", "$HOME\.agents\skills")) {
    New-Item -ItemType Directory -Force $dest | Out-Null
    if (Test-Path "$dest\$skill") {
        Write-Warning "$dest\$skill already exists; review it, then remove or rename it yourself"
    } else {
        Copy-Item -Recurse "skills\$skill" "$dest\$skill"
    }
}
```

Personal install, Linux/macOS:

```bash
skill="review-changes"   # or "plan-task", "handoff", "qa-browser", "implement-task", "pmc"
for dest in "$HOME/.claude/skills" "$HOME/.agents/skills"; do
  mkdir -p "$dest"
  if [ -e "$dest/$skill" ]; then
    echo "$dest/$skill already exists; review it, then remove or rename it yourself" >&2
  else
    cp -R "skills/$skill" "$dest/$skill"
  fi
done
```

Install only for one agent by keeping just its directory in the list.

Project install: same commands with the destination changed to
`<project>\.claude\skills` and/or `<project>\.agents\skills` (use `/` on
Linux/macOS), where `<project>` is the repository where you want the skill.

The agent may need a restart to see a new skill. Whether the skill then
behaves as intended in either agent has **not been tested**; compatibility is
NOT VERIFIED. The Linux/macOS commands have not been run.

## What the tools do and do not tell you

- `validate_skills.py` checks structure and metadata. It does not show that a
  skill works, is good, or is safe.
- `score.py` counts what human reviewers labeled. It does not judge whether a
  finding is correct and does not promise deterministic model results.
- The skill's read-only rule is an instruction to a model, not a permission
  enforced by the environment. See [docs/security.md](security.md).

## License

MIT for original content. See [LICENSE](../LICENSE).
