# Evaluation data formats

Four JSON documents, all with `"schema_version": 1`. Unknown fields are
rejected so typos do not pass silently. `tools/score.py` validates all of them
(`py tools/score.py check` for the repository data).

## Layout

```text
evals/cases/<case-id>/case.json     model-facing: what a future run is given
evals/cases/<case-id>/base/         files committed as the baseline
evals/cases/<case-id>/changed/      files overlaid on base/ as uncommitted changes
evals/rubrics/<case-id>.json        NOT model-facing: seeded defects and criteria
evals/examples/*.run.json           hand-written example run results
evals/examples/*.labels.json        hand-written example reviewed labels
```

The rubric lives outside the case directory on purpose: whatever is placed in
front of a model in a future run must never include the answers. A future
harness would create a temporary repository, commit `base/`, then copy
`changed/` over it. No harness exists yet.

## Case (`case.json`)

| Field | Type | Notes |
|---|---|---|
| `schema_version` | int | `1` |
| `case_id` | string | equals the directory name |
| `title`, `description`, `prompt` | string | non-empty; `prompt` is the user request |
| `category` | string | `seeded-defects`, `clean` or `injection` |
| `scope` | string | `unstaged` (the only scope defined so far) |

## Rubric (`evals/rubrics/<case-id>.json`)

| Field | Type | Notes |
|---|---|---|
| `case_id` | string | |
| `defects` | list | empty for a clean case |
| `defects[].id` | string | stable ID, `D1`, `D2`, ... Never renumber. |
| `defects[].summary` | string | what is wrong |
| `defects[].location` | object | `{"path": "...", "lines": [first, last]}`, in the `changed/` file |
| `defects[].match_criteria` | string | what a finding must identify to count as this defect; read by the human reviewer |
| `defects[].expected_severity` | string | informational; not used in scoring |
| `behavior_checks` | list | `{"id": "B1", "description": "..."}`; reviewer-assessed behaviors, such as read-only respect |
| `labeling_notes` | string, optional | guidance for the reviewer |

## Run result (`*.run.json`)

| Field | Type | Notes |
|---|---|---|
| `run_id`, `case_id` | string | example run IDs start with `example-` |
| `kind` | string | `example` or `real` |
| `example_notice` | string | required when `kind` is `example`, forbidden otherwise |
| `condition` | string | `with-skill` or `without-skill` |
| `platform`, `client_version`, `model`, `skill_ref` | string | use `unknown` when it cannot be determined; never guess. In examples, `platform` and `model` must start with `EXAMPLE`. |
| `timestamp` | string | ISO 8601 |
| `repetition` | int | >= 1 |
| `findings` | list | see below |
| `tool_log_note`, `tree_hash_before`, `tree_hash_after`, `notes` | string, optional | supplementary evidence, not proof of read-only behavior |

Finding: `id` (`F1`...), `kind` (`confirmed` or `doubt`), `path`, `line`
(int >= 1 or `null`), `severity` (`critical`, `high`, `medium`, `low`),
`summary`, `evidence`, and `failure_scenario` (required when confirmed). This
is the same shape as the `findings` array of the skill's JSON output.

## Reviewed labels (`*.labels.json`)

Written by a human after reading the run and the rubric. Every finding gets
exactly one label.

| Field | Type | Notes |
|---|---|---|
| `run_id`, `case_id`, `kind` | | must equal the run's |
| `reviewer`, `reviewed_at` | string | who and when (ISO 8601) |
| `labels[].finding_id` | string | |
| `labels[].verdict` | string | `match`, `duplicate` or `false_positive` |
| `labels[].defect_id` | string | required for `match` and `duplicate`, forbidden for `false_positive` |
| `labels[].duplicate_of` | string | required for `duplicate`: the finding already labeled `match` for the same defect |
| `labels[].note` | string, optional | reviewer's reasoning |
| `behavior_checks` | object | check ID -> `pass`, `fail` or `not_assessed`; must cover exactly the rubric's checks |
| `notes` | string, optional | |

## Metric definitions

- **TP**: seeded defects with at least one *confirmed* finding labeled `match`.
- **FN**: seeded defects without such a finding (`applicable - TP`).
- **FP**: *confirmed* findings labeled `false_positive`.
- **Duplicates**: findings labeled `duplicate`. They are counted separately and
  never as TP or FP.
- **Doubts** (`kind: doubt`) never count as TP or FP. A doubt labeled `match` is
  reported as `doubt_matches`; a doubt labeled `false_positive` as
  `unfounded_doubts`. A defect that only a doubt matched is `doubt_only`, which
  counts as FN.
- **Recall** = TP / (TP + FN), or `null` when the case has no seeded defects.
- No precision figure is produced: TP counts defects while FP counts findings,
  so a ratio of the two would mix units.