# Architecture

## Goals and non-goals

PMC Agent Skills provides portable skills and a way to check them honestly.

Non-goals for now: an enforcing orchestrator, remote services, or anything that
runs models automatically. The installers only copy files.

## Components

```text
skills/<name>/SKILL.md (+ references/)   the portable skill
tools/validate_skills.py                 structural validation (PyYAML + explicit rules)
tools/score.py                           metrics from reviewed labels; data checks
evals/cases, evals/rubrics               model-facing material and answers, kept apart
evals/examples                           hand-written format demonstrations
tests/                                   unittest, standard library
```

Two kinds of checking are kept separate on purpose:

1. **Structural validation** is deterministic: the same files always give the
   same result. It says whether the files match the format.
2. **Behavior evaluation** measures what a model did in a run. Models are not
   deterministic, so results are measurements with variance, never guarantees.
   See [evaluation-methodology.md](evaluation-methodology.md).

## Portability

`SKILL.md` uses the fields of the Agent Skills specification. The one Claude Code
extension is `disable-model-invocation`, used by `pmc` and `handoff`. Each platform's
discovery path is different, so `skills/` in this repository is a source
directory that is copied into `.claude/skills/` or `.agents/skills/`; neither
agent discovers `skills/` by itself.

## Dependencies

One development dependency: PyYAML, pinned exactly (`requirements-dev.txt`).
Reason: YAML parsing is a solved problem and a hand-written parser would be a
liability. The scorer needs only the standard library.

## Roadmap (not implemented, no tools exist)

A possible future optional plugin for marketing video. It is a direction, not a
commitment: nothing in this repository implements, references or prepares it.
## Relationship with PMC Design Harness

The two are separate repositories with separate versions.

| Rule | Reason |
| --- | --- |
| Neither imports code or reads files from the other | Each one installs, tests and releases alone |
| Integration means installing both into the same project | No configuration or absolute path links them |
| `pmc-*` and `design-*` names do not collide | Both can live in one `.claude/` folder |
| Each ships its own guard (Python here, Node there) | A shared package would add a dependency for about one file of rules |

If both guards are enabled they both run, and the stricter answer applies.
