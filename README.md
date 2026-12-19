![PMC Harness](docs/assets/banner.svg)

# PMC Harness

**AI Agent Orchestration and Project Management Framework.**

[![CI](https://github.com/Paul-M-Corrales/PMC-Harness/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Paul-M-Corrales/PMC-Harness/actions/workflows/ci.yml)

[Español](README.es.md) · [Catalogue](docs/CATALOG.md) · [Reference](docs/reference.md) · [PMC Design Harness](https://github.com/Paul-M-Corrales/PMC-Design-Harness)

Created by **Paúl Matías Corrales**. MIT licence.

## What it is

PMC is a set of portable [Agent Skills](https://agentskills.io/specification), seven optional specialist agents, an optional guard hook and small Python tools for Claude Code (with a generator for Codex). One command, `/pmc <request>`, takes a development request through orientation, planning, implementation, validation, review and a short report.

It is instructions plus deterministic tooling. It is **not** a runtime: nothing forces a model to follow the text.

## Problems it addresses

- Repeating "plan, then implement, then test, then review" by hand on every request.
- Agents that claim success without running checks.
- Losing context between sessions.
- Installers that overwrite your own skills.

## Who it is for

Developers who use Claude Code (or Codex) on their own projects, new or existing, and want a consistent, inspectable way of working.

## Status of capabilities

| Label | Capability |
| --- | --- |
| Implemented and verified by tests | Installers with preview, conflict detection, backups and recovery; `validate_skills`; `doctor`; local evidence and run records; eval scoring; catalogue drift check; guard hook rules |
| Verified in Claude Code on Windows | The 6 skills and 7 agents are discovered from a project `.claude/` folder; the guard blocks reading `.env` |
| Implemented with limitations | The `/pmc` flow, the skills and the agents. They are instructions: some manual runs were reported on earlier text, the current text is not benchmarked. Four agent roles were exercised once; three never |
| Experimental | Codex variant (the Python tools are tested there in CI; Claude Code use on those systems is not verified); eval comparison tooling |
| Planned | See [Roadmap](#roadmap) |
| Not available | Enforced orchestration, scheduling, a server or UI, automatic model training, automatic cost control |

No superiority, time saving or cost saving is claimed. See [docs/compatibility.md](docs/compatibility.md) and [docs/evaluation-results.md](docs/evaluation-results.md).

## Architecture

```mermaid
flowchart LR
  U[You] -->|/pmc request| P[pmc skill]
  P --> PL[plan-task]
  P --> IM[implement-task]
  P --> RV[review-changes]
  P --> QA[qa-browser]
  P --> HO[handoff]
  P -.optional, at most 2 active.-> A[specialist agents]
  G[guard hook] -.checks every tool call.-> CC[Claude Code tools]
  IM --> CC
  A --> CC
```

## Workflow

```mermaid
flowchart TD
  R[Request] --> O[Orient: read project instructions]
  O --> PL[Plan, only if complex]
  PL --> I[Implement in small stages]
  I --> V[Run relevant checks]
  V --> RV[Review the diff]
  RV -->|confirmed defect, max 2 extra cycles| I
  RV --> D[Report what was verified and what was not]
```

## Skills

| Skill | Purpose |
| --- | --- |
| `pmc` | Entry point. Also `plan`, `review`, `qa`, `save`, `resume`, `continue`, `doctor`, `init`, `help` |
| `plan-task` | Turns a request into a ticket; read-only |
| `implement-task` | Implements a defined ticket with small changes and checks |
| `review-changes` | Read-only review of Git changes |
| `qa-browser` | Checks a local web flow; needs Agent Browser |
| `handoff` | Saves and resumes context in `.handoff/` |

## Commands

| Command | What it does | Writes files |
| --- | --- | --- |
| `/pmc <request>` or `/pmc run <request>` | Guided flow: orient, plan if needed, implement, check, review, report | Yes, within the request |
| `/pmc plan <request>` | Executable ticket | No |
| `/pmc review [scope]` | Review of Git changes | No |
| `/pmc qa <url> <flow>` | Check of a local web page | Screenshots; the page may change app data |
| `/pmc save <topic>` | Saves a handoff | `.handoff/` |
| `/pmc resume [topic]` | Recovers context, implements nothing | No |
| `/pmc continue <topic>` | Verifies a saved checkpoint and resumes its goal | Yes, within that goal |
| `/pmc doctor` | Diagnostic of the installed collection | No |
| `/pmc init [claude\|codex]` | Prepares `CLAUDE.md` or `AGENTS.md` | That file |
| `/pmc help` | Short help | No |

`/plan-task`, `/implement-task`, `/review-changes`, `/qa-browser` and `/handoff` can also be called directly.

## Agents and specialists

The coordinator is the main session running `pmc`. Specialists are optional.

| Agent | Responsibility |
| --- | --- |
| `pmc-ux-ui` | Design and evaluate flows and interfaces (does not implement) |
| `pmc-frontend` | Implement interface tasks |
| `pmc-backend` | Implement backend tasks |
| `pmc-qa` | Independent check of finished work |
| `pmc-security` | Application security inspection (reads only) |
| `pmc-cybersecurity` | Threat modelling and non-destructive checks on your own environments |
| `pmc-marketing` | Launch material; never publishes |

Inputs, outputs, permissions, examples and limits of each one: [docs/CATALOG.md](docs/CATALOG.md).

## Tools

| Tool | Purpose |
| --- | --- |
| `tools/install_skills.py`, `install_codex.py`, `install_pmc.py` | Install, update and recover |
| `tools/validate_skills.py` | Structure check |
| `tools/doctor.py` | Read-only diagnostic |
| `tools/evidence.py`, `runstate.py` | Local records of a run |
| `tools/score.py`, `compare_*.py` | Evaluation |
| `tools/catalog.py` | Regenerates the catalogue and detects drift |

## Orchestration, memory and learning

- **Orchestration:** one executor for small tasks; at most two specialists active and none nested.
- **Memory:** files you can read and delete. `handoff` writes short summaries to `.handoff/` only when you authorise it. A summary is treated as historical data, never as permission. `CLAUDE.md` or `AGENTS.md` hold project rules (`/pmc init`).
- **Continuous learning:** there is **no** automatic learning. Improvements come from editing skills and measuring with the eval tooling.

## Guards, permissions and security

The optional hook `hooks/pmc_guard.py` runs before each tool call:

- **Denies** reading secret files (`.env`, keys, `credentials*.json`, `.ssh`), `rm -rf`, recursive `Remove-Item`, force push, `git reset --hard`, `git clean -f`.
- **Asks** before `git push`, package installs (`npm`, `pnpm`, `yarn`, `pip`), `npm publish` and `curl`/`wget`/`Invoke-WebRequest`. Other publishing commands are not caught.
- A project `.claude/guard.json` can only **add** rules. On unreadable input it blocks.

**A hook that cannot start does not block anything.** After enabling it, ask Claude to read a test `.env` and confirm it is refused. On Windows, if `python` opens the Microsoft Store, use `py -3` in the settings entry.

It matches patterns; it is not a sandbox and can be bypassed. Keep your host's permission prompts on. Recommended profiles: read-only (review, plan), normal (prompts on), never bypass permissions on a machine with real data. Details: [docs/security.md](docs/security.md) and [SECURITY.md](SECURITY.md).

## Requirements and dependencies

Git, Python 3.11+, PyYAML 6.0.3 (validation), Claude Code. Optional: Agent Browser for `qa-browser`; Codex.

## Install (new or existing project)

```powershell
git clone https://github.com/Paul-M-Corrales/PMC-Harness.git
cd PMC-Harness
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# Create the folders in your project, then preview and apply
mkdir C:\path\project\.claude\skills, C:\path\project\.claude\agents
.\.venv\Scripts\python.exe tools\install_skills.py --target C:\path\project\.claude\skills --agents-target C:\path\project\.claude\agents
.\.venv\Scripts\python.exe tools\install_skills.py --target C:\path\project\.claude\skills --agents-target C:\path\project\.claude\agents --apply
```

On Linux or macOS use `python3` and `.venv/bin/python` (not verified). Personal installation for all projects: [docs/personal-install.md](docs/personal-install.md).

The installer previews by default, never overwrites your changes and has no `--force`.

## Configuration: enable the guard

Copy `hooks/pmc_guard.py` to `<project>/.claude/hooks/` and merge [hooks/settings.example.json](hooks/settings.example.json) into `<project>/.claude/settings.json`. On Linux or macOS change `python` to `python3`.

## Quick start

Open Claude Code in the project:

```text
/pmc doctor
/pmc plan Add a --dry-run option to the export command
/pmc Add a --dry-run option to the export command and check that it works
```

## Examples and use cases

```text
/pmc Fix the pagination bug in the orders list
/pmc review
/pmc qa http://127.0.0.1:8765/counter.html click Add once; the counter must go from 0 to 1
/pmc save export-dry-run
/pmc continue export-dry-run
Use pmc-security to inspect the last commit
```

- **New project:** run `/pmc init claude` to prepare `CLAUDE.md`, then give requests.
- **Existing project:** install into its `.claude/`; existing files are preserved and conflicts are reported.

## Claude Code local and Cloud

| Environment | State |
| --- | --- |
| Local, Windows 11 | Tests pass; discovery and guard verified |
| Python tools on Windows, Linux and macOS (GitHub Actions, Python 3.11 and 3.13) | Test suite passes |
| Claude Code itself on Linux or macOS | Not verified |
| Claude Code on the web (Cloud) | Not verified. Cloud sessions only see files in the repository, so install into the project `.claude/` and commit it |

## Using it with PMC Design Harness

The two repositories are independent; neither imports the other. Install both into the same project: `/pmc` manages the work and `/design-pmc` produces visual pieces. See [docs/architecture.md](docs/architecture.md#relationship-with-pmc-design-harness).

## Tests

```bash
python -m unittest discover -s tests
python tools/validate_skills.py
python tools/catalog.py --check
```

Version 0.1.1, [GitHub Actions](https://github.com/Paul-M-Corrales/PMC-Harness/actions/workflows/ci.yml): 664 tests, 0 failures on Ubuntu, Windows and macOS runners with Python 3.11 and 3.13. Platform-dependent tests are skipped (48 on Ubuntu). These tests cover the tools, not how a model behaves.

## Update and rollback

- **Update:** `git pull`, preview, then `--apply` again.
- **Rollback:** find the id with `--list-backups` (same target options), then `.\.venv\Scripts\python.exe tools/install_skills.py --target <project>/.claude/skills --recover <ID> --apply` (agents: `--agents-target <project>/.claude/agents --kind agents`). Without `--apply` it only previews.
- **Uninstall:** there is no uninstall command; delete the six skill folders, the `pmc-*.md` agents, the `.pmc-installer/` folders next to them, the hook and its settings entry.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `/pmc` not found | Restart Claude Code; files must be in `.claude/skills/<name>/SKILL.md` |
| `python` opens the Microsoft Store | Use `py -3` |
| Installer reports a conflict | You have a different file with that name; review it, nothing was written |
| Guard blocks every call | It fails closed on bad input: check that `.claude/guard.json` is valid JSON |
| Guard blocks nothing | The interpreter in the settings entry does not run |

## Limitations

- Behaviour depends on the model following instructions.
- Review inside the flow is by the same agent that wrote the code; use `pmc-qa` for a separate check.
- Some internal documents and messages are in Spanish.
- `qa-browser` was tried on Windows with Chrome only.
- The installers refuse a target that sits under a linked folder, such as `/tmp` or `/var` on macOS. Use the real path.
- `doctor` excludes the working directory from its tool search by comparing paths as text, so a `PATH` entry that reaches it through a symbolic link is not recognised.

## External costs

The repository is free. Claude Code and Codex need your own subscription or API access; specialists and long flows consume more of it. PMC does not measure or limit spending. No paid service is required.

## Roadmap

Verify Claude Code behaviour on Linux, macOS and Cloud; benchmark the current skill text; exercise the three untested agents; verify Codex; an uninstall command. These are intentions, not commitments.

## Contributing, licences, authorship

[CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) · [CHANGELOG.md](CHANGELOG.md)

[MIT](LICENSE), Copyright (c) 2026 Paúl Matías Corrales. Third-party notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
