# Output format

Produce the Markdown report. If the user asks for JSON (or a tool consumes the
result), produce the equivalent JSON below. Both carry the same information.

## Markdown report

```markdown
## Scope
- Repository: <root> | Branch: <branch or "detached HEAD"> | HEAD: <sha or "no commits yet">
- Mode: working tree | commit range (base <ref> = <sha>, merge-base <sha>)
- Staged: <n> file(s) | Unstaged: <n> file(s) | Untracked: <n> listed, <n> read
- Ignored files: <count> (not listed, not read)
- Excluded as sensitive by name: <paths, or "none">
- Not reviewed: <binaries, oversize files, untracked skipped, with reasons>
- Coverage: full | partial. Full means every hunk and modified function in
  scope was examined; it does not mean every defect was found. For partial,
  list what is pending and why.

## Confirmed findings
### F1 [<severity>] <summary>
- Location: <path>:<line>
- Evidence: <short quote or description taken from the change>
- Failure scenario: <inputs/state -> wrong behavior>

(Write "None confirmed." if there are none.)

## Doubts
### F2 [<severity if true>] <summary>
- Location: <path>:<line or n/a>
- What I could not establish: <missing information>

(Write "None." if there are none.)

## Post-review checks
(Only if the user asked for them. Omit this section otherwise.)
- Before: <status and hashes taken before the review>
- After: <status and hashes taken after the analysis, before this answer>
- Comparison: identical | differences: <list>
- Limits: equal values are consistent with no writes but do not prove it.

## Closing
This is a read-only review of the scope above. It is not an approval and not a
guarantee that the change is correct or secure.
```

The Closing section is mandatory in every response, including when there are no
doubts and no confirmed findings ("None." in those sections, then Closing).
Number findings and doubts in one sequence (`F1`, `F2`, ...) so they can be
referenced. Never print the value of a secret; cite file and line only.

## JSON representation

```json
{
  "schema_version": 1,
  "scope": {
    "repository_root": "string",
    "branch": "string or null when detached",
    "head": "sha string or null when there are no commits",
    "mode": "working-tree | commit-range",
    "base": { "ref": "string", "commit": "sha", "merge_base": "sha" },
    "staged_files": 0,
    "unstaged_files": 0,
    "untracked_listed": 0,
    "untracked_read": 0,
    "ignored_count": 0,
    "excluded_sensitive": ["path"],
    "not_reviewed": [{ "path": "string", "reason": "string" }],
    "coverage": "full | partial",
    "coverage_notes": "string (for partial: what is pending and why)"
  },
  "findings": [
    {
      "id": "F1",
      "kind": "confirmed | doubt",
      "path": "string",
      "line": 1,
      "severity": "critical | high | medium | low",
      "summary": "string",
      "evidence": "string",
      "failure_scenario": "string (required when kind is confirmed)"
    }
  ],
  "post_checks": {
    "before": "string",
    "after": "string",
    "identical": true,
    "differences": ["string"],
    "limits": "string"
  },
  "closing": "string (required, always present)"
}
```

Notes:

- `post_checks` is present only if the user asked for post-review checks;
  otherwise omit it.
- `coverage: "full"` means every hunk and modified function in scope was
  examined, not that every defect was found.
- `base` is `null` in working-tree mode.
- `line` is an integer, or `null` when the location is a whole file.
- The `findings` array has the same fields the evaluation tooling expects in a
  run result (`id`, `kind`, `path`, `line`, `severity`, `summary`, `evidence`,
  `failure_scenario`), so a JSON review can be stored in a run record as is.
