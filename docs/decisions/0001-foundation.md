# 0001 - Foundation decisions

Date: 2026-11-05. Status: accepted by the project owner.

## Decisions

1. Name: PMC Agent Skills. Target repository: Paul-M-Corrales/ai-skills-PMC.
2. Audience: developers using Claude Code and Codex. Main docs in English, a
   starter guide in Spanish. MIT license for original content.
3. First deliverable: the `review-changes` skill.
4. Prefer native capabilities and the Agent Skills standard. No orchestrator,
   custom installer or remote services for now.
5. Portable `SKILL.md`: only the six standard fields, and no `allowed-tools`.
   Reason: that field is experimental in the standard, has different semantics
   per platform, and is undocumented for Codex on the page read.
6. Validation with PyYAML plus explicit rules, not a hand-written YAML parser.
   The reference tool `skills-ref` is documented by its authors as
   demonstration-only; its source was not reviewed. PyYAML is pinned to 6.0.3.
7. Install by manual copy. The repository's `skills/` directory is a source;
   neither agent discovers it directly.
8. Rubrics are stored outside the model-facing case material.

## Project policy stricter than the standard

- Unknown frontmatter fields are errors (the standard lists six fields;
  platforms differ on extra fields: Claude Code ignores unknown ones, claude.ai
  and API uploads reject them).
- `name` is ASCII `a-z`, `0-9`, `-`.
- YAML duplicate keys are errors.

## Sources (read 2026-11-05)

- https://agentskills.io/specification (the `.md` variant, in full)
- https://code.claude.com/docs/en/skills (sections on locations, frontmatter,
  command names, invocation, `allowed-tools`, troubleshooting)
- https://learn.chatgpt.com/docs/build-skills (target of the redirect from
  https://developers.openai.com/codex/skills; read in full)
- https://github.com/agentskills/agentskills/tree/main/skills-ref (README and
  `pyproject.toml` only)
- https://pypi.org/project/PyYAML/ (version 6.0.3; installed and imported
  successfully in this project's virtual environment on Python 3.11.2)

## Limits

Compatibility with Claude Code and Codex is not verified. No model was run.