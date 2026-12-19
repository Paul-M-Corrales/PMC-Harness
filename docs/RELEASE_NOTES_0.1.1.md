# PMC Harness 0.1.1

AI Agent Orchestration and Project Management Framework for Claude Code. Cross-platform testing and documentation
release; skills and agents do not change.

## Changes
- Continuous integration on Windows, Linux and macOS.
- Command tables, Spanish catalogue and installation guides in both languages.
- Test fixes for hosted Windows and macOS runners.
- The sample notes server binds without a host name lookup; its check waits up to 60 s for a server to start.

## Features
- Six skills (`pmc`, `plan-task`, `implement-task`, `review-changes`, `qa-browser`, `handoff`) and seven `pmc-*` agents.
- Claude Code and Codex installers that preview by default and do not overwrite your changes.
- Validation, diagnostic, evidence and evaluation tools, and a guard hook.

## Install
```bash
git clone --branch v0.1.1 https://github.com/Paul-M-Corrales/PMC-Harness.git
```
Then follow [the README](https://github.com/Paul-M-Corrales/PMC-Harness/blob/v0.1.1/README.md#install-new-or-existing-project)
([español](https://github.com/Paul-M-Corrales/PMC-Harness/blob/v0.1.1/README.es.md)).

## Usage examples
```text
/pmc doctor
/pmc plan Add a --dry-run option to the export command
/pmc Fix the pagination bug in the orders list
/pmc review
```

## Verified
- GitHub Actions: 664 tests, 0 failures on Ubuntu, Windows and macOS with Python 3.11 and 3.13.
- Local Claude Code on Windows 11: skill discovery and the guard hook (checked for 0.1.0).

## Compatibility
The Python tools are tested on the three systems. Claude Code behaviour on Linux and macOS, Claude Code on the web
and Codex are **not** verified.

## Known limitations
- Skill and agent behaviour is not benchmarked and depends on the model following instructions.
- The guard hook matches patterns. It is not a sandbox and can be bypassed.
- Installers refuse targets under linked folders, such as `/tmp` or `/var` on macOS.
- `doctor` does not recognise a `PATH` entry that reaches the working directory through a symbolic link.
- `qa-browser` was tried on Windows with Chrome only. There is no uninstall command.
- Some internal documents and messages are in Spanish.
