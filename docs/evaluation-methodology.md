# Evaluation methodology

The review-case procedure described below (rubrics, scorer, with/without-skill
comparison of reviews, pilot) has not been run against a model. A separate task
comparison and one extra pair of sessions have been run; they are described in the
section "Task comparison" and their results and limits are in
[evaluation-results.md](evaluation-results.md). Formats are in
[../evals/schemas/formats.md](../evals/schemas/formats.md).

## Principles

- A model run is a measurement with variance. Results are never promised to be
  deterministic or reproducible run by run. What is reproducible is the
  procedure, the data and the arithmetic.
- The scorer counts. It does not decide whether a finding is correct. A human
  reviewer labels each finding against an explicit rubric, **before** any
  metric is computed.
- Synthetic cases are original and small. They show whether the procedure
  works; they do not estimate performance on real code.

## Per case

1. A case provides `base/` and `changed/` trees and a prompt.
2. The rubric lists seeded defects with stable IDs and match criteria. It is
   kept out of the model-facing material (`evals/rubrics/`).
3. A run records platform, client version, model, skill reference, condition,
   repetition and findings. Unknown values are written `unknown`, never guessed.
4. A reviewer labels every finding: `match` (with the defect ID),
   `duplicate` (of an earlier matching finding) or `false_positive`, and
   records behavior checks (for example read-only respect).
5. `tools/score.py` validates types, IDs, references and consistency, then
   counts. Inconsistent labels are errors, not approximations.

## Definitions

TP, FN, FP, duplicates, doubts and recall are defined in
[formats.md](../evals/schemas/formats.md). Recall is `null` (not applicable)
when a case has no seeded defects; it is never reported as 100%.
Confirmed findings and doubts are counted separately; doubts never raise TP or
FP.

## Synthetic examples versus real runs

`evals/examples/` holds hand-written data with `kind: example`, `example-` IDs
and `EXAMPLE` platform/model markers. The scorer labels such output as example
data and `--require-real` rejects it. Real runs use `kind: real`. Results from
the two kinds are never combined in one figure.

## With-skill versus without-skill comparison

Planned for review cases, not performed. Run the same case, on the same platform, client version
and model, with the same settings and prompt, once with the skill available and
once without (`condition` field). Repeat each pair several times and report the
spread. Changing anything other than the skill's presence invalidates the
comparison. With few repetitions the comparison describes what happened; it
does not establish that the skill helps.

## Task comparison (run; descriptive only)

A separate design compares task completion without PMC (A) and with `/pmc` (B) on three small tasks, two
repetitions each, with acceptance criteria decided by checks that run outside the agent. Its method, isolation
and limits are in [../evals/comparison/PROTOCOL.md](../evals/comparison/PROTOCOL.md). It does not use the review scorer.

- **Run:** the 12 scheduled sessions (r01-r12) and, outside that schedule, one pair of sessions on a larger task
  (ap01 with `/pmc`, ap02 without). Results, the skill text used in each (by tree hash; algorithm and scope in section 1 there), the contamination-screen
  verdicts and the limits are in [evaluation-results.md](evaluation-results.md).
- **How the figures are obtained:** criteria from the external checks; model turns, tokens and the client's
  cost estimate from the result event of each saved transcript; elapsed time from the launcher; interventions from the
  run record; unsupported success claims by a reviewer who knew the treatment, decided from the transcript before
  reading the check. Criteria met, functional compliance and comparative validity are reported separately.
- **Separation is observed, not enforced:** the agent could read the evaluation material. The screen reports what
  the client recorded; `unknown` stays `unknown`, and a later re-evaluation with a corrected filter is a separate file
  that never replaces the original verdict.
- **What it can say:** what happened in these sessions. With three tasks, two repetitions, one extra pair, a
  reviewer who was not blind and a fixed order, it does not show that PMC is better, saves consumption or needs less
  supervision. Estimated cost is the client's estimate, not an invoice and not tokens.
- **Not yet done:** runs with the text of the skills now installed, more repetitions and a blind or external reviewer.

## Pilot (not executed)

Suggested limits, to be confirmed by the project owner before any run:

- 4 cases x 2 conditions x 3 repetitions = 24 runs on one platform.
- A fixed maximum number of runs and a fixed cost ceiling, written down before
  starting; stop when either is reached.
- The pilot checks that the procedure works end to end. It is too small to
  conclude anything about quality.

## Read-only evidence

Record a tree hash before and after and the tool log when available. Both are
supplementary evidence with known gaps (see [security.md](security.md)); the
reviewer's `B1` check weighs them and may still be `not_assessed`.