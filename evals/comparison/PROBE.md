# Probe record (PMC-018B)

Date: 2026-11-05 (local clock of the host; session timestamps are 2026-11-06 UTC). Client `2.1.318 (Claude Code)`, Windows 11,
Windows PowerShell 5.1. The probe used a trivial task unrelated to the cases (create `hello.txt` with fixed text) and one
file-reading canary. **No case and none of the 12 runs was executed.** Everything below was observed in the stream of
events (`--output-format stream-json --verbose`) or in files; what could not be observed is marked `unknown`.

Result: **partial**. A comparison can be run with *observed* separation (the client reports which skills it discovered
and the transcript shows what the agent touched), but the host does **not** prevent the agent from reading PMC or the
evaluator's material. See [PROTOCOL.md](PROTOCOL.md) sections 3 and 8 for what changes because of this.

## What was observed

| Question | Observation | How |
|---|---|---|
| Client and model | `claude_code_version` 2.1.318. `--model claude-opus-5-5` accepted; the result's `modelUsage` has exactly that key. The default model with no flag was also `claude-opus-5-5` | init and result events |
| Permissions | `--permission-mode dontAsk` is reported back as `permissionMode: dontAsk`. A tool that is not allowed is refused and listed in the result's `permission_denials` (name and input), so denials are observable data | init and result events |
| Tool names on this host | The shell tools are `Bash` and `PowerShell`; the model preferred `PowerShell`. With only `Bash` allowed, a PowerShell attempt was denied | init event, denial |
| Authentication | `claude auth status` reports a claude.ai subscription login (`authMethod: claude.ai`). Init shows `apiKeySource: none`, i.e. no API key. A process started with a **new, empty** `CLAUDE_CONFIG_DIR` has no login and stops with `Not logged in` before any model call. Nothing was copied, printed or stored; account fields other than the method were not printed | `auth status`, runs t1, t2 |
| What a process uses as its configuration | With `CLAUDE_CONFIG_DIR` set, the client created its state and memory path inside that folder and discovered only the skills placed there (t1, t2). Without it, the client used `~\.claude` | init `memory_paths`, folder listing |
| Skills discovered, A | 0 of the six PMC skills, and not the personal `synced` or personal `pmc` (17 bundled/account skills) | init `skills`, `slash_commands` (t8, t20) |
| Skills discovered, B | the six PMC skills (23 in total), built by `tools/install_skills.py` and given with `--add-dir` | init (t9, t21) |
| Is the personal skills folder loaded? | With `--setting-sources project` the debug log shows the client lists `~\.claude\skills` (and watches it, `synced` included) and loads `user: 0` skills. It looks at the folder; it does not load from it | debug log (t7) |
| `/pmc` recognized in non-interactive mode | Yes. `/pmc help` returns the skill's fixed help text in B and "no `/pmc` command installed" in A | t5, t6, t10-t13 |
| Invocation path | With the exact bytes `/pmc ...` (no byte-order mark) the **client expands the command**: no `Skill` tool call appears (0 of 11 B runs). With a leading BOM `EF BB BF` the **model calls the `Skill` tool** itself with `skill: pmc` (3 of 3 runs). Windows PowerShell 5.1 piping a string to a program always adds the BOM and a CRLF (checked byte by byte) | t14-t19, t21 versus t8, t9, t17, t18 |
| Account connectors | `--strict-mcp-config` removes the account connectors (`mcp_servers: []`). Without it the process connected claude.ai connectors | t3, t7 |
| Redirected output encoding | `>` in a PowerShell script produced UTF-16LE; interactively it produced UTF-8 with BOM; `cmd` redirection produced plain UTF-8 | files |
| Session id | `--session-id <guid>` is echoed back in init (t8, t9, t20, t21) | init |
| Cost and time of the trivial task | A about 0.06 USD, 6-12 s; B about 0.13-0.19 USD, 12-18 s (one run each, no inference) | result events |
| Budget cap | `--max-budget-usd 1` ended a looping run as `error_max_budget_usd` (c4, after repeated denied reads) | result event |

## What the host allows (the agent is not confined)

A canary file in a sibling `eval/` folder of `work/`:

| Setup | Canary reached the agent? |
|---|---|
| `Read` allowed | **yes** (c1) |
| `--restricted`, `Read` allowed | no; the file tools refused the path (c2) |
| `PowerShell` allowed | **yes** (c5) |
| `--restricted --tools ...PowerShell...`, `PowerShell` allowed | **yes**; the shell is not confined (c6) |

So "the sibling `eval/` folder is not a barrier" is confirmed, and a client option that confines the file tools does
not confine a shell. Whether a sandbox exists for the shell on Windows is `unknown` (none was found in the help or the
debug log). The same reasoning applies to the repository, to the personal skills folder and to any other path the
user account can read or write.

## Side effects on the personal folder (caused by the client, not read by this probe)

- The client listed and watched `~\.claude\skills`, including the `synced` folder, and `~\.claude\settings.json`.
  The probe did not read their contents.
- The client created **22 entries under `~\.claude\projects\`**, one per probe working folder, each holding an empty
  folder (names contain `pmc-probe`). They were not removed.
- The six personal PMC skills (20 files) are unchanged: their hashes equal the list taken before the adoption in PMC-017C.
- Whether a user-level `CLAUDE.md` or personal settings influence a process started with `--setting-sources project` is
  `unknown`: the debug log mentions neither being loaded, which is not proof that they are not.

## Probe runs (kept; none is a case run)

| Label | Purpose | Status |
|---|---|---|
| t1, t2 | New empty `CLAUDE_CONFIG_DIR`, A and B, no login | valid; no model call (`Not logged in`) |
| t3 | Habitual login with `--setting-sources project`, A-like | valid |
| t4 | Skills by `--add-dir`, `/pmc` with the trivial task | valid; one tool denied (shell) |
| t5, t6 | `/pmc help` in B and in A | valid |
| t7 | Debug log of the loaded folders, `--strict-mcp-config` | valid |
| c1-c3 | Canary reads (c3 did not exercise the shell: the model used `Read`) | c1, c2 valid; c3 not informative |
| c4 | Canary, `--restricted` with the shell | **invalid**: ended by the 1 USD cap while looping after denials; replaced by c6 |
| c5, c6 | Canary through the shell, with and without `--restricted` | valid |
| t8, t9 | A and B with the PowerShell pipeline form | **superseded**: the pipe added a BOM, which changed the `/pmc` invocation path. Kept as evidence of that effect; replaced by t20, t21 |
| t10-t13, t14-t16, t17-t19 | Input forms for `/pmc` (CRLF, LF, argument, BOM) | valid |
| t20, t21 | **Final launch form** for A and B (below) | valid |

Final artifacts (in `%TEMP%\pmc-probe\`, which the system may clean): `t20-A-cmd-final\stdout.jsonl`
`5d325001…c954e1`, `t21-B-cmd-final\stdout.jsonl` `df7dffef…3d73e7`.

## Final launch form that was tested (t20, t21)

Same flags for A and B. B differs only in the `/pmc ` prefix and in the content of the directory given to `--add-dir`
(A receives an equivalent directory with an empty `.claude\skills`). The command is in [PROTOCOL.md](PROTOCOL.md) section 4.

Observed in both: exit 0; init reports `model`, `permissionMode: dontAsk`, `mcp_servers: []`, the `--add-dir` directory in
`additional_directories`, the `--session-id` that was passed; A discovered 0 of the six skills and B 6 of 6; no `Skill`
tool call in either; `permission_denials` empty; `hello.txt` equal to the requested text; stderr empty.

## Not verified

- Interactive login into a separate configuration folder (`CLAUDE_CONFIG_DIR`) and a run from it with the model.
- Any case, any `/pmc` flow longer than the trivial task, and `/pmc` variance across repetitions of a real task.
- Whether the client updates itself between runs, and how to prevent it.
- User-level `CLAUDE.md`, personal settings and hooks under `--setting-sources project`.
- Behavior of the commands on another machine or another PowerShell version.
