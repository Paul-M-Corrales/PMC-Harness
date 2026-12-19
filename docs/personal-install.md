# Personal installation

[Español](personal-install.es.md)

`skills/` and `agents/` are the sources of the workflow and the roles. `tools/install_skills.py` installs the Claude Code variant; `tools/install_codex.py` generates the Codex variant from the same sources. `tools/install_pmc.py` is a single entry point for `claude`, `codex` or `both`. Preview is the default. No hooks or global configuration changes are made by these installers.

## Destinations

| Client | Personal skills | Roles | Manifest and backups |
| --- | --- | --- | --- |
| Claude Code | `~/.claude/skills/<6 skills>/` | `~/.claude/agents/pmc-*.md` | `.pmc-installer/` inside the skills and agents folders |
| Codex | `~/.agents/skills/<13 skills>/` | `~/.codex/agents/pmc-*.toml` | `~/.codex/.pmc-codex/manifest.json` and `backups/<id>/` |

The Codex paths follow its documentation for [skills](https://learn.chatgpt.com/docs/build-skills) and [subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents). The installer does not write to `~/.codex/skills/.system`.

## From a clean clone

PowerShell:

```powershell
git clone https://github.com/Paul-M-Corrales/PMC-Harness.git
cd PMC-Harness
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

# Choose claude, codex or both. Read the JSON preview first.
.\.venv\Scripts\python.exe -B tools/install_pmc.py --engine claude --home "$env:USERPROFILE"
.\.venv\Scripts\python.exe -B tools/install_pmc.py --engine claude --home "$env:USERPROFILE" --apply
```

On macOS or Linux use `python3 -m venv .venv`, `.venv/bin/python`, and omit `--home` to use your home folder. Python 3.11+ and PyYAML 6.0.3 are needed to validate the sources; the installer never installs dependencies. To update, preview again and repeat `--apply`.

The common entry point checks every selected destination first. With `--engine both`, a conflict on either side blocks both before writing. Other files and settings such as `~/.codex/config.toml` are preserved; a different file without a valid ownership hash is a conflict. There is no `--force`.

A `both` installation is not atomic: if the second client fails after the first was applied, the result reports a partial failure and the backup ids of the first. Recover explicitly with those ids.

## Recovery

Replace `<ID>` with the id printed when applying. Each client has its own.

```powershell
.\.venv\Scripts\python.exe -B tools/install_codex.py --personal-home "$env:USERPROFILE" --recover <ID> --apply

.\.venv\Scripts\python.exe -B tools/install_skills.py --target "$env:USERPROFILE\.claude\skills" --recover <SKILLS_ID>
.\.venv\Scripts\python.exe -B tools/install_skills.py --target "$env:USERPROFILE\.claude\skills" --recover <SKILLS_ID> --apply
.\.venv\Scripts\python.exe -B tools/install_skills.py --agents-target "$env:USERPROFILE\.claude\agents" --kind agents --recover <AGENTS_ID> --apply
```

For a single project, `tools/install_codex.py --project <root>` writes `.agents/skills`, `.codex/agents` and `.pmc-codex` there. A personal installation does not move or adopt project installations.

## Verification and limits

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_install_codex tests.test_install_pmc tests.test_codex_agents tests.test_install_skills -q
```

These tests check format, hashes and locations. Selecting custom PMC subagents was not demonstrated in Codex CLI 0.163.0, and no automatic Claude to Codex transfer was demonstrated. A client with stricter read policies can discover the skills and still block project reads.
