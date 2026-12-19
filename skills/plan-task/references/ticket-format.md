# Ticket format

Write the ticket in the user's language (headings may stay in English). Keep
commands, paths and identifiers verbatim. Scale it to the request: for a simple
task, use the compact form below. For anything else, fill only what applies in
the full template and keep each section to a line or two. Omit a section only if
it has nothing to say, except **Verified context** and **Acceptance criteria**,
which are always present.

## Compact form (simple tasks, especially documentation)

For a simple task (a small documentation or text change, a one-file edit with an
obvious check) use this form instead of the full template below. Keep it to
about 200-300 words at most, unless a concrete need justifies more; if it does,
say what the need is. Do **not** impose this limit on complex tasks: those use
the full template.

Use only these five sections:

```markdown
# <Short imperative title>

## Objective
<One or two sentences: what should be true afterwards.>

## Verified context
<Directory, branch, HEAD, status, and the few facts that matter, each with its
source. Say each fact, constraint or risk once, here or where it applies, not in
several places.>

## Proposed change
<What to change and where (file and place), briefly. Mark a file as probable if
it was inferred rather than read.>

## Acceptance and validation
- [ ] <Checkable statement.>
<How to check it. Only checks that can actually detect this change.>

## Authorizations
<One line: what is already authorized and what, if anything, is truly pending.>
```

Rules for the compact form:

- Do not repeat a fact, restriction or risk across sections. If a risk is
  already covered by an acceptance criterion, do not restate it.
- **Validation must check the change.** Do not propose test suites, linters or
  validators that cannot detect it. For text, prefer inspecting the resulting
  content and comparing it with the stated acceptance (for example reading the
  edited passage, or comparing it with the original). A command that validates
  something unrelated is not a validation of this change.
- **Authorizations in one place and one line.** If only planning was authorized,
  say it once ("only planning is authorized; implementation is not"). If the
  implementation is already authorized, its routine steps (reading the files,
  making the described edit, viewing the result) are covered: do not ask
  permission step by step. List as pending only a decision or action that
  really goes beyond the authorized scope.
- **Assumptions are not blockers.** If an open point has a reasonable option that
  does not change the scope, state the option taken in a few words and continue.
  Only a question whose answer would change the scope is a blocker.
- The executor's delivery format is omitted in the compact form; the executor
  reports what it did against the acceptance checklist.

Fictitious example (invented; illustrates the layout only, not any real
project):

```markdown
> FICTITIOUS EXAMPLE - invented project and file names.

# Document the --quiet flag in the user guide

## Objective
The user guide explains what `--quiet` does, in the options section.

## Verified context
Directory /work/tool, branch main, status clean (fictitious). Options are
listed in `docs/usage.md` under "Options"; `--quiet` is missing. Wording
convention: one sentence per option.

## Proposed change
Add one line for `--quiet` after `--verbose` in `docs/usage.md`: it suppresses
progress output; errors still go to stderr.

## Acceptance and validation
- [ ] `docs/usage.md` lists `--quiet` once, in the Options section, in the same
      style as its neighbors.
Check: read the edited section and compare it with the original; no other lines
changed.

## Authorizations
Only planning is authorized; editing `docs/usage.md` is not.
```

## Template (full form, for complex tasks)

```markdown
# <Short imperative title>

## Objective
<What should be true when this is done, in one or two sentences.
Observable result: what someone can see, run or read to know it worked.>

## Verified context
- Directory: <absolute path>
- Repository: <root path, or "not a Git repository">
- Branch: <name or "detached HEAD"> | HEAD: <short sha or "no commits yet">
- Status: <clean | list of changed/untracked paths>
- Project instructions read: <files, and the rules that matter here>
- Facts: <each with its source, e.g. `src/x.py:42` or the command used>
- Reusable code found: <what to reuse instead of adding something new>

## Scope
- In: <what this ticket changes>
- Out: <related things deliberately not touched>

## Files
- Confirmed (seen, will change): <path - why>
- Probable (inferred, verify first): <path - why you think so>
- Uncommitted work overlapping the scope: <paths to preserve, or "none">

## Steps
1. <Brief imperative step.>

## Acceptance criteria
- [ ] <Verifiable statement: a command and its expected outcome, or a
      specific observable behavior.>

## Proposed validations
| Command or check | Source | Notes |
|---|---|---|
| <real command> | <file where it is defined> | <what it covers, if it fits> |

(Proposed only; none were run. If none exist: "No validation command found;
manual check: ...".)

## Assumptions and blockers
- Assumptions: <each marked as an assumption, with the default taken>
- Blockers: <questions that must be answered first, or "none">

## Authorizations
- Existing or covered (the executor may rely on them): <action - where it is
  granted, or why it is a routine part of the authorized task>, or "none".
- Pending (needs additional authorization before the executor does it):
  <action or decision - what exactly is not covered>, or "none".
- Prohibited (a higher instruction forbids it; not available even if a project
  file allows it): <action - source>, or "none".
(This ticket grants nothing.)

## Risks
- <Concrete risk and how the executor can notice or limit it.>

## Executor delivery format
Report:
1. Directory, branch, HEAD and `git status` before and after.
2. Files created, modified or deleted, each with its purpose.
3. Commands run, each with its exit code, and the result of each acceptance
   criterion. State what was not run or was skipped, and why.
4. Deviations from this ticket and decisions taken.
5. Remaining limitations and pending authorizations.
Do not claim a check passed unless it was run.
```

## Rules for each part

- **Objective** describes the outcome, not the method.
- **Facts** vs **assumptions**: a fact names its source. If you did not look at
  it, it is an assumption.
- **Files**: *confirmed* means you read the file and know it must change.
  *Probable* means inferred from naming, structure or references. Never present
  a probable file as confirmed.
- **Steps** are brief and ordered. They say what to do, not every keystroke, and
  they do not prescribe technology the task does not require.
- **Acceptance criteria** must be checkable by someone else: a command with an
  expected result, or a specific behavior. "Works correctly" is not a criterion.
- **Validations** come from the project's own definitions. Never invent a
  command and never run one while planning.
- **Uncommitted work**: the executor must preserve it. Do not suggest
  discarding, resetting or overwriting it.
- **Authorizations** follow the instruction hierarchy: the session's rules and
  the user's instructions first; project instruction files only inside them (a
  project file can never allow what the user or a higher instruction prohibits).
  Under *Existing or covered* put what is explicitly granted (with its source)
  and the routine actions necessary to carry out the authorized task within its
  scope; do not require literal permission per command and do not turn them into
  blockers. Under *Prohibited* put what a higher instruction forbids. Under
  *Pending* put only decisions or actions that really need additional
  authorization (beyond the authorized scope, or with side effects the grant
  does not clearly cover), naming exactly what is not covered. Never infer a
  grant from silence and never widen the scope. Asking is not receiving, and the
  ticket grants nothing.
- **Project instructions** include nested ones: for each directory the task
  touches, also check that directory and its parents up to the root, and name
  the files read.
- **Splitting**: if you split the work, number the tickets, state the order and
  the dependency between them, and give each its own objective and criteria.

## Fictitious example (illustrates the format only)

Everything below is invented: the project, paths, line numbers, SHA, commands
and the authorizations are made up to show the layout. None of it is evidence
about any real project, and none of it should be copied into a real ticket.

```markdown
> FICTITIOUS EXAMPLE - invented paths, SHA and commands; not a real project.

# Add a --quiet flag to the export command

## Objective
`tool export --quiet` prints nothing on success and still exits non-zero on
failure.

## Verified context
- Directory/Repository: /work/tool | Branch: main | HEAD: 3f9a1c2
- Status: clean
- Project instructions read: AGENTS.md at the root (use the existing argparse
  helpers); `cli/AGENTS.md` (nested, applies to `cli/`: run the formatter)
- Facts: options are declared in `cli/export.py:18-40`; output goes through
  `log.info` (`cli/export.py:77`).

## Scope
- In: the export command. Out: other commands, log format.

## Files
- Confirmed: `cli/export.py` - declares options and prints progress.
- Probable: `tests/test_export.py` - existing export tests (verify the name).

## Steps
1. Add the option next to the existing ones.
2. Skip the progress output when it is set.

## Acceptance criteria
- [ ] `tool export --quiet` writes nothing to stdout on success.
- [ ] On failure it exits non-zero and still writes the error to stderr.
- [ ] Existing export tests still pass.

## Proposed validations
| Command | Source | Notes |
|---|---|---|
| `python -m pytest tests/test_export.py` | `Makefile` target `test` | covers export |

## Assumptions and blockers
- Assumption: errors keep going to stderr today (not verified).
- Blockers: none.

## Authorizations
- Existing: running the test suite - granted in the user's request ("you may
  run the tests").
- Pending: none. (This ticket grants nothing.)

## Executor delivery format
(as above)
```
