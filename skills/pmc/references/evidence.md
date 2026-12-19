# Evidence of a run

A small, local record that lets someone review a run later. It separates four
things that are easy to blur:

- **Checks actually executed**: what was run or inspected, what was expected, what
  was observed, and whether the criterion was met.
- **Agent observations**: what the agent noticed or decided. Not a check.
- **Historical data reported by someone else**: for example "the tests passed last
  week". Always with its source; never counted as a result of this run.
- **Not verified**: everything that was not checked.

It does not make a run reproducible, and it is not authenticated or tamper-proof:
anyone with write access can edit it. Hashes only help notice accidental changes.

## When it is written

Only when the user authorizes saving evidence. Without that authorization the work
continues normally and the final report gives the same separation in the chat. Do
not ask for permission just to enable this.

Two different authorizations, never inferred from each other:

- **Checkpoint**: a short handoff summary (section 5a of the workflow).
- **Evidence**: selected check outputs under `.handoff/evidence/`.

A checkpoint authorization does not cover saving output excerpts, and an evidence
authorization does not cover writing a handoff summary. The user can grant both.

## Where

`<root>/.handoff/evidence/<topic>-<id>/`, a new folder for every run (`<id>` is a
UTC time plus random characters). Nothing earlier is overwritten. The topic follows
the handoff rules (letters, digits, `-` and `_`; see `handoff/references/handoff-format.md`).
The folder uses the same local exclusion (`/.handoff/`) as handoff and is verified
with `git check-ignore`. If Git does not report it as ignored, say so as a failure
of the save and leave the decision to the user; delete, move and stage nothing.

## How

Use the tool packaged with this skill, with the Python resolved as in the workflow
(section 4a), always with `-B`. It never runs the commands it records: run each
check yourself, then record it. Every command prints one JSON object.

PowerShell, with the Python that was resolved (`$py`) and the packaged tool (`$ev`);
`$run` is the folder that `init` printed:

```powershell
$py = 'C:\Tools\Python311\python.exe'   # the interpreter actually used (example path)
$ev = "$HOME\.claude\skills\pmc\scripts\evidence.py"
& $py -B $ev init --root 'C:\work\project' --topic clamp --objective 'Add clamp()' `
    --criterion 'clamp() exists' --criterion 'edge cases pass' `
    --installed-root "$HOME\.claude\skills" --skill pmc --client claude-code `
    --authorization 'user authorized saving evidence for this task'
$run = '<the directory printed by init>'
& $py -B $ev add-check --dir $run --id c1 --criterion AC1 --status pass `
    --command "& 'C:\Tools\Python311\python.exe' -B -m unittest discover -s tests" `
    --cwd 'C:\work\project' --expected 'OK' --observed 'Ran 6 tests, OK' --exit-code 0 `
    --output-text 'Ran 6 tests in 0.01s - OK'          # or --output-file <file with a selected excerpt>
& $py -B $ev note --dir $run --kind file_created --text 'src/clamp.py'
& $py -B $ev note --dir $run --kind file_created --text 'tests/test_clamp.py'
& $py -B $ev note --dir $run --kind unverified --text 'AC2: not re-run after the last edit'
& $py -B $ev finish --dir $run --review self --cycles-used unknown
& $py -B $ev check --dir $run
```

Other note kinds: `observation`, `historical` (needs `--source "<who/where>"`),
`pending`, `decision`, `file_modified`, `partial`. A superseding check adds
`--supersedes <id>`.

Exit codes: 0 done; 1 done but partial or refused (nothing was written when an input
is refused); 2 could not be done (arguments, missing PyYAML, a failed preflight).

Order of work: `init` once at the start; run each check, then `add-check`; record
the checks of the final state **after the last relevant change**; `note` for
observations, historical data (with source), unverified aspects, pending items and
the files this run created or modified (not earlier changes); `finish`; report.

### Recording rules

- **One path per file note.** Each `note --kind file_created` or `file_modified` holds
  exactly one path, and each file needs its own invocation (see the two `file_created`
  lines above). Do not put several paths in one `--text`. A comma can be part of a
  legitimate file name, so the tool never splits a path on commas; a name with a comma is
  recorded whole, as one path.
- **Record the command that was really run.** Copy it as it was executed: the executable
  exactly as invoked, its arguments, and the directory it ran in (`--cwd`). If an explicit
  path to the interpreter or tool was used, keep that path (quoted if it has spaces)
  instead of replacing it with a generic `python` or `pytest`. In PowerShell, keep the call
  operator as typed (`& 'C:\Tools\Python311\python.exe' -B -m unittest ...`). A shortened
  or generic command is a different command.
- **Criteria that share one run.** One execution can cover several criteria. Record one
  check per criterion with the same command, directory and exit code, and say in
  `--observed` that the output is shared ("same run as c1"). Store the excerpt on one of
  them only. These checks are **not** independent executions: do not present them as
  several runs, and do not count them as extra evidence of the same result.

```powershell
& $py -B $ev add-check --dir $run --id c2 --criterion AC2 --status pass `
    --command "& 'C:\Tools\Python311\python.exe' -B -m unittest discover -s tests" `
    --cwd 'C:\work\project' --expected 'OK' --observed 'Same run as c1 (shared output); edge-case tests included' `
    --exit-code 0
```

## What is recorded

- Identifier, start and end with time zone, objective, acceptance criteria (`AC1`,
  `AC2`, ...), the authorization note.
- Directory, root, branch, HEAD or "no commits yet". Client, model and tool
  versions are `unknown` unless known; never guessed.
- The skills actually used and the SHA-256 of their files, read from the installation
  that was really used (`--installed-root`). A skill that cannot be read safely is
  recorded as unavailable, not invented.
- Per check: criterion, command and directory (or method), expected, observed, exit
  code when there is one, status, selected output and its hash, and the phase.
- Review (none, self, separate), correction cycles used (`unknown` unless known; never
  turned into 0), and pending items.

## Status

`pass`, `fail`, `blocked`, `not_run`, `not_applicable`.

- `pass` only when the check was executed and the criterion was met: it needs the
  expected and the observed result, and the exit code when there is a command.
- `blocked`, `not_run` and `not_applicable` need a reason.
- Every check has a phase. `final` is the state being delivered. When a relevant
  change is made afterwards, record the new check with `--supersedes <id>`: the old one
  becomes `earlier` and no longer counts. A replacement must be for the same criterion
  as the check it replaces; the tool refuses any other. The earlier check, including a
  failed one, stays in the record. If it was not run again, supersede it with a
  `not_run` check and declare the criterion as not verified.
- A criterion is met only with a passing final check. Otherwise it must be declared
  unverified (`note --kind unverified`, starting with its exact id, as in `AC2: ...`;
  `AC10: ...` does not declare `AC1`). A criterion whose final checks are all
  `not_applicable` is not met: the record can be valid and the outcome is still
  `partial`. `all_criteria_met` requires every criterion to have a passing final check.
  Do not call the run complete while a criterion is not met.

## What the tool checks, and what it cannot

It validates fields and internal coherence: the required fields of each status,
identifiers, time zones, the hash of every stored extract, and which criteria have a
passing final check. It **cannot** verify that the agent really ran a command, that the
recorded exit code or output are the real ones, or that what was observed satisfies the
criterion in substance. Those stay the agent's statements, and a reviewer has to judge
them.

Paths: before listing, reading or writing `outputs/`, the whole chain (`.handoff`,
`evidence`, the run folder, `outputs`) must be ordinary directories, not symbolic links
or junctions; `add-check`, `check` and `finish` refuse otherwise. An `--output-file`, the
local exclude file chosen by Git and the repository root are checked along every
ancestor, not only the last component, so a link anywhere above them is rejected (give
files by their real path).

## Privacy

- No full transcripts and no environment dumps. Store only selected, reviewed
  excerpts, each under 64 KiB.
- Do not copy secrets or sensitive files. Redact or omit sensitive content, and then
  record that the evidence is partial (`note --kind partial`).
- The tool refuses text that matches a few well-known secret shapes (in every persisted
  text: objective, criteria, client, version, model, `--tool`, commands, observations and
  excerpts) and files with sensitive-looking names. That scan is a heuristic: passing it is **not** evidence
  that nothing sensitive is present, so review what you store anyway.

## Failure reporting

If saving fails, report two separate things: the result of the work, and the failure
to persist. A failed save never turns a failed app into a success, nor the reverse.
A `check` that finds problems means the record is incomplete or inconsistent, not
that the work failed.
