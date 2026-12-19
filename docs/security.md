# Security

## Instruction versus enforcement

`review-changes` tells the model to be read-only. That is an **instruction**.
Nothing in the skill prevents a model from calling a write tool. Permissions
**enforced by the environment** are a different thing and must be configured in
the agent itself.

The same goes for `disable-model-invocation: true` on `pmc` and `handoff`: the client documents it as stopping
Claude from loading the skill on its own, not as a barrier against reading files, running commands or writing through other
tools, and it changes no authorization (not tested with a model).

- Claude Code: the `allowed-tools` frontmatter field pre-approves tools for a
  turn; it does not restrict which tools exist, and the documentation warns that
  a repository skill can grant itself broad access. To block tools, use
  permission `deny` rules (and the Claude Code-only `disallowed-tools` field).
  Source: Claude Code skills documentation, read 2026-11-05.
- Codex: the documentation page read does not describe `allowed-tools`. Its
  effect there is unknown. Whether Codex's sandbox settings can enforce
  read-only was not checked.
- This project deliberately does not set `allowed-tools` in the skill.

For a review where read-only matters, run the agent with write permissions
denied by its own settings, and do not rely on the skill text.

## Untrusted content

Diffs, files, commit messages and comments are data. A file can contain text
that tries to steer the reviewer. The skill instructs the model to ignore such
text and not to automatically call it a defect. The `injection-cache-ttl`
eval case measures this; it does not prove immunity.

## Secrets

The skill filters sensitive paths by name before requesting any content or
diff, for tracked and untracked files. A name filter is a precaution: it misses
secrets under ordinary names and can exclude harmless files.

## Git hardening

The skill's Git commands avoid pagers, external diff programs, text conversion
filters, optional index locks and the filesystem monitor hook. This reduces the
chance that repository configuration runs a program during a review; it is not a
sandbox.

**Git filters.** `status` and `diff` can run a configured `filter.<driver>.clean` or
`.process` command to compare a file with the index, even with `--no-ext-diff` and
`--no-textconv`. Reproduced in throwaway repositories (filters that only write a marker file).
The skills now require a preflight before the first `status` or `diff`
(`skills/review-changes/references/git-commands.md`, section 0; the same text in `handoff`,
`plan-task` and `implement-task`): list the names of the configured `filter.*` keys (never their
commands, which can hold sensitive information) and neutralize each driver with
`-c filter.<driver>.clean= -c filter.<driver>.process= -c filter.<driver>.required=false` for that
invocation only, changing no configuration; if the names cannot be listed, or a driver name cannot be
passed reliably, `status` and `diff` are not run. Tested with real Git on Windows
(`tests/test_git_commands.py`): no marker with the procedure, the control still runs the filters,
changes are still detected, configuration and files are untouched. Limits: it is an instruction the
model must follow, not an enforcement; it is not a sandbox and does not cover every way Git or its
configuration can run a command, or a driver added after the preflight; a file whose raw form differs
from its filtered form (keyword expansion, large-file pointers) can look modified; Linux and macOS were
not run by the author for this change.

**Tool lookup in the doctor.** On Windows `shutil.which` also searches the current directory, so a
`git.cmd` or `agent-browser.cmd` placed in a project folder could be detected and then run by
`--probe-tools` (reproduced with fictitious tools). `tools/doctor.py` now searches only the absolute
entries of `PATH`, in order, never adds the current directory, skips empty and relative entries and an
entry equal to the working directory, never probes a file in the working directory, reports what it
omitted and why, and runs nothing without `--probe-tools`. Limits: a tool in an absolute `PATH` entry
that someone else controls is still chosen; the probe runs `<tool> --version` with a timeout and no shell,
nothing more; the diagnostic remains a convenience, not isolation.

## Evidence of read-only behavior

Two complementary signals can be recorded in a run: a tree hash before and
after, and the tool log. Neither is proof:

- A hash of the working tree misses changes outside it, ignored files, changes
  that are undone, and anything the hashing method does not cover.
- A tool log depends on what the platform records; it can be incomplete and may
  not capture every side effect of a command.

Treat a clean hash and a clean log as consistent with read-only behavior, not as
a guarantee.

## Renamed secrets

Filtering paths one by one is not enough: a sensitive file renamed to an
innocuous name would appear as a plain addition with its full content. The
skill therefore fixes rename and copy detection explicitly (so the user's
`diff.renames` setting cannot change it), reads `--name-status -z` correctly
(renames and copies carry two paths), and excludes a change as a unit when
**either** path is sensitive. This applies to staged, unstaged and commit-range
changes. If a sensitive tracked file was deleted or renamed away, untracked
files are listed by name only and not read, because Git cannot pair an
untracked file with a deletion.

Limits: the filter cannot detect a rename or copy that Git does not recognize
(heavy edits, detection skipped on large changes), a copy of an untracked
file, or a secret stored under an innocuous name.

`tests/test_git_commands.py` reproduces the problem and checks the documented
commands and rule against a throwaway repository built from a fictitious
marker. It shows the commands and the rule behave as described. It does not
show that a model will follow them.

## Symbolic links and junctions

`validate_skills.py` rejects any symbolic link or Windows junction inside a
skill (the skill directory, `SKILL.md`, reference files, directories, any
extension). Links are detected with `lstat` before anything is opened, listed or
descended into, and Markdown links are checked lexically without resolving
through links, so the tool does not read link targets outside the skill. Other
Windows reparse points, such as OneDrive cloud placeholders, are not treated as
links.

This is a best-effort check at validation time. It is not isolation: a path can
be swapped between the check and the read if the file system changes
concurrently, and ancestors of the directory you pass in are not inspected.

Note: the previous version walked directories with `os.walk(followlinks=False)`.
On Windows with Python 3.11 that call still descends into junctions (checked
with a probe in a temporary directory), and `read_text` follows file symlinks.
Both paths are now closed.

## The tools

`validate_skills.py` loads YAML with a safe loader and does not execute
anything from a skill. It does not certify the safety of a skill.

## Optional guard hook

`hooks/pmc_guard.py` is a PreToolUse hook for Claude Code. The default patterns are in `DEFAULTS` inside that file; a project `.claude/guard.json` can add `denyRead`, `denyCommands` and `askCommands` and cannot remove any. It fails closed on unreadable input, but a hook whose interpreter cannot start does not block. It is not a sandbox.
