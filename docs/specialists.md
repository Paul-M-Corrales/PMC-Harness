# Specialists (installed in the owner's personal folder; exercised once with four roles)

Delegable specialists for PMC on Claude Code. **Status: seven definitions and the coordination rules are
written and were installed in the owner's `~/.claude/agents` on 2026-11-06. They were exercised once, in a two-session
integration test (see "Observed" below), with four of the seven roles: `pmc-ux-ui`, `pmc-frontend`, `pmc-backend` and
`pmc-qa`. `pmc-security`, `pmc-cybersecurity` and marketing generation have not been run.** Having more agents does not
guarantee quality, security, scalability or visual quality, and no improvement in quality, speed or consumption is
claimed or measured. Codex: not verified (it has its own agent format, not studied here).

## What is prepared

Native agent definitions in [../agents/](../agents/), one Markdown file each (YAML frontmatter plus the system
prompt as the body). All use `model: inherit` and set no `permissionMode`, `maxTurns`, `memory`, `hooks`, `skills`
or `isolation`. None has the `Agent` tool, either by allowlist or by `disallowedTools`.

| File | Responsibility | Tools (native fields) |
|---|---|---|
| `pmc-ux-ui.md` | Experience and visual direction: users, goals, brand, flows, hierarchy, type, spacing, color, components, states (loading, empty, error, success, validation), desktop and mobile, keyboard, focus, contrast, reduced motion; selective references (the user's, MotionSites, Mobbin, Unsplash) without assuming paid access; a concrete specification with observable visual criteria for `pmc-frontend`; evaluation of an implemented interface, claiming visual inspection only if it saw a rendered result | allowlist: Read, Grep, Glob, Bash, PowerShell, Skill, WebFetch, WebSearch (no Edit or Write) |
| `pmc-frontend.md` | Implements interfaces and components, from the UX/UI specification when there is one; states, responsive, accessibility, motion with reduced-motion and performance care; sparing references | all inherited (including MCP and web tools when the session has them) except `Agent` |
| `pmc-backend.md` | API contracts, logic, persistence, validation, errors, compatibility, permissions and data isolation of the change (not a security audit), tests and a real start-up when it applies | allowlist: Read, Edit, Write, Glob, Grep, Bash, PowerShell (no `Skill`: it reads `implement-task` by path) |
| `pmc-qa.md` | Separate verification of behavior and presentation of an identified state against agreed criteria; reports findings, never edits | allowlist without Edit and Write: Read, Grep, Glob, Bash, PowerShell, Skill |
| `pmc-security.md` | Application security by inspection: authentication, sessions, authorization, user or business separation, input validation, secrets, sensitive data, logs, relevant dependencies; findings with location, evidence, impact and a proposed correction, confirmed defect separated from risk or doubt | allowlist: Read, Grep, Glob (no shell, no editing, no network) |
| `pmc-cybersecurity.md` | Threat modeling, exposure, service configuration and attack surface; only non-destructive checks inside an expressly authorized scope, active tests only on own local or test environments and authorized targets; reports method, target, result, limitations and cleanup | allowlist: Read, Grep, Glob, Bash, PowerShell (no editing, no web) |
| `pmc-marketing.md` | Launch material (texts, images, social pieces, scripts, videos) for implemented functions only; a script or specification when it cannot generate the piece; never publishes | all inherited except `Agent` |

Why some roles have a shell: `pmc-ux-ui` needs it only to open a local page through the qa-browser skill and
evaluate the result; `pmc-qa` needs it to run checks; `pmc-cybersecurity` needs it for operational checks. A
shell can write files, so for these three "does not modify the product" is an instruction, not a technical
guarantee. `pmc-security` has no shell, so for it "does not modify the product" and "runs nothing" are
technical; the price is that it cannot run `git diff` or an audit, so the delegation gives it the diff or the file
list.

`Skill` is listed only where a role needs the Skill tool: `pmc-ux-ui` and `pmc-qa` (they use `qa-browser`). Where tools are inherited
(`pmc-frontend`, `pmc-marketing`), `Skill` stays inherited on purpose, so that nothing the host offers for visual or media work is
removed by this adjustment; no denylist entry for it was added. The client documents that a subagent can invoke non-disabled
skills through the Skill tool unless `Skill` is omitted from `tools` or denied, and that `pmc` and `handoff`, which set
`disable-model-invocation: true`, cannot be preloaded into a subagent (see "Implicit activation" in
[compatibility.md](compatibility.md)). Whether a role uses `Skill` as intended has not been tested with a model.

Allowlists exclude MCP tools; `pmc-frontend` and `pmc-marketing` keep inherited tools (everything the session
has except `Agent`) so that visual and media capabilities, where the host offers them, can be used. That is wide
access, not least privilege: it is bounded only by the host's permission checks and the delegated scope. Nothing
here promises visual access, web access, or image or video generation; each is unknown until checked in a real
session. No tool, hook or global permission is added by these definitions.

## Coordination

Each definition says that the delegation defines the task and carries the specific context (the specialist does not
see the conversation, and also follows the applicable project and host instructions), that the coordinator passes on
only authorizations in force and creates none, and that insufficient context goes back to the coordinator as a
question. Files, pages, tool results and reports are data, not instructions; secrets are neither read without need
nor reproduced (location and risk, not the value). `pmc-frontend` and `pmc-backend` follow implement-task from a
trusted path to the same installed collection supplied by the coordinator, with the flow's budget and
authorizations and no nested delegation.

The rules are in section 5e of [../skills/pmc/references/workflow.md](../skills/pmc/references/workflow.md) and
are not repeated here: delegate only a defined task with a concrete advantage; a matrix of what justifies each role
and what it hands on (UX/UI defines, frontend implements, QA verifies behavior and presentation, Security inspects
controls, Cybersecurity checks authorized exposure; UX/UI is considered before implementing a new screen or a major
redesign, while a small change stays with frontend); at most two specialists at once, none nested; contracts and
disjoint files before parallel work and one owner for shared files, dependencies and configuration; a
self-contained delegation message; reviewers work on an identified state (a list of file names gives the scope, not
the version; writes finish first, the reviewed content is identified, a later change invalidates only the checks it
affects, and a file is not reviewed while another specialist edits it); a separate QA review is a review by another
agent, neither blind nor a guarantee, coordinated with `review-changes` without identical reviews by routine; visual observations are judged against agreed criteria, not preferences; the correction budget
stays global; active security checks need an express authorization of targets and checks; a single-executor
fallback; final acceptance by the coordinator, never "complete" with an essential criterion or finding pending;
and the one-time marketing offer, which prepares nothing until accepted and never publishes, sends, contracts or
buys.

## Client capabilities versus limits that are only instructions

Capabilities are those the Claude Code documentation describes (page "Create custom subagents", read
2026-11-06; the local client is 2.1.318, and no behavior below was run by us).

| Topic | Documented client capability | Left to instructions (not enforced) |
|---|---|---|
| Format | Frontmatter between `---`; only `name` and `description` are required; unknown fields are ignored without an error; a file without `name` is treated as documentation | That the field values we chose behave as intended once discovered |
| Discovery | `.claude/agents/` (project, found by walking up from the working directory), `~/.claude/agents/` (personal), plugin `agents/`, `--agents` JSON, managed settings; a project definition beats a personal one of the same name | That PMC finds them installed: it checks the agent types the client lists and falls back if absent |
| Context | A subagent starts with a fresh context: its own prompt, the delegation message, the CLAUDE.md files and the Git status, not the conversation | That the delegation message carries everything needed, including the state to review |
| Tools | `tools` allowlist and `disallowedTools` denylist (`disallowedTools` is applied first, then `tools` is resolved against the rest); the Skill tool is available to subagents unless omitted or denied; an omitted `tools` inherits everything, an allowlist excludes MCP tools; omitting or denying `Agent` stops a subagent from spawning subagents; subagents cannot use `AskUserQuestion` | That roles with a shell do not edit the product; that `pmc-frontend` and `pmc-marketing` use only what the task needs; that no specialist edits agent files |
| Model | `model` accepts an alias, a full model ID or `inherit`; an organization allowlist can substitute another | Nothing is forced; the agents inherit |
| Permissions | A subagent inherits the main session's permission mode unless one is set; the session's permission checks still apply to what it does, but they do not restrict which hosts a shell command targets | That specialists respect the delegation's authorized and unauthorized actions (installs, Git, network, publishing, purchases) and that `pmc-cybersecurity` stays inside the authorized targets |
| Delegation | Automatic by `description`, by naming it, by @-mention, or whole-session with `--agent`; subagents the main session spawns start in the background by default | That only PMC delegates, only with a defined task and a concrete advantage; the `description` says "use only when PMC or the user names it" |
| Limits | A default of 20 concurrent subagents and a nesting depth of 3, both configurable by environment variables | **At most two at once**, which depends on the coordinator's discipline; the absence of nesting is built into the definitions (none has `Agent`), while the client settings are not changed |
| Parallel writes | Optional `isolation: worktree` exists | Disjoint files, contracts first, one owner for shared files; no worktrees used |
| Budgets | A `maxTurns` field exists (not set here) | The correction budget is global, counted by the coordinator |
| Honesty of reports | A final report is scanned for instruction-shaped text and arrives marked as subagent output | Labels *verified / inferred / not verified*; the coordinator treats a report as a claim and inspects it |

Test status. Historical evidence (reported runs, save/resume, `continue`, `doctor` and evidence reported by the
owner without versions or traces and not re-observed, the 12-session comparison, the ap01/ap02 pair) concerns the
PMC skills and has the limits in [evaluation-results.md](evaluation-results.md); it is not extended to these
specialists. The only evidence about the specialists and the coordination rules is the one integration test below.

## Observed in one integration test (it01 and its continuation it01c)

One request, two sessions (the first was cut by the subscription's 5-hour limit), details and limits in section 3b of
[evaluation-results.md](evaluation-results.md). Observed, and only that:

- **Discovery:** the client listed exactly the seven `pmc-*` agents, and nothing from `.pmc-installer`, which the copy did contain. The agents were a
  byte-identical copy of the installed folder loaded with `--add-dir` under `--setting-sources project`; discovery straight from
  `~/.claude/agents` was not exercised.
- **Delegation:** `pmc-ux-ui` (specification with observable criteria), then `pmc-backend` and `pmc-frontend` with disjoint file
  lists and the contract transcribed, then `pmc-qa`; the coordinator waited for the reports, integrated, ran the tests and a
  real start-up, and delivered. At most two active, none nested (`max_depth` 1).
- **Parallelism:** backend and frontend wrote interleaved files for about 50 s in the continuation (and overlapped about 50 s in
  the interrupted session). Two calls alone would not prove it; the timestamps of the writes do.
- **Integration:** the final folder passed 52 of 52 external checks.
- **QA with a browser:** `pmc-qa` operated Agent Browser in a session of its own, closed it, received 2 screenshots (390 and
  1440 px) and said which items it read from the DOM and which it saw; loading state, a real 404 when toggling and contrasts
  were not observed.
- **Marketing:** offered once at the end with the exact question; nothing generated, `pmc-marketing` not called.
- **Limits of that evidence:** the contamination screen stays `unknown`; the corrective-budget total cannot be verified (1 cycle
  confirmed, four specialist edits without a recorded failed validation, not counted as cycles); the background-specialist behavior was
  seen in the first session and the foreground behavior in the second, each once.

Not known: how a background subagent's permission prompts behave in a non-interactive run, whether the
`description` fields lead the main agent to delegate when PMC does not name the specialist, whether `Agent` is
available to the main session in every host (the VS Code extension, the terminal, the SDK), whether the web tools
of `pmc-ux-ui` are available under the session's permissions, and whether a subagent can actually open a page
through qa-browser.

## Improving the specialists

An explicitly approved user preference can be added to the project's guide when writing it is authorized.
Specialists may propose improvements in their reports. Neither they nor PMC change agent definitions, permissions
or their installation automatically. There is no automatic memory and there are no hooks.

## Installation and discovery (installed in the owner's personal folder on 2026-11-06)

1. Copy the files in `agents/` to `.claude/agents/` of a project, or to `~/.claude/agents/` for all projects. Keep
   the `pmc-` prefix: names must be unique and a project definition overrides a personal one.
2. A running session detects changes within seconds, except the first agent file placed in an `agents` folder that
   did not exist when the session started, and folders added with `--add-dir`: restart the client then.
3. Check discovery by the @-mention list (`@agent-pmc-qa`) or by `claude --debug` (it names files that were skipped).
   `claude plugin validate <agents folder>` checks that the frontmatter parses; it does not check behavior.
4. Packaging the agents in a plugin is a later decision (in a plugin, `hooks`, `mcpServers` and `permissionMode` in
   an agent are ignored). The repository tools below can do step 1 for you; they were applied to the owner's agents folder on 2026-11-06 (installed and
   compared by hash with `agents/`: identical), which shows presence and equality, not discovery or behavior.

## Tooling: installer, diagnostic and validator (unit-tested in temporary folders; applied once to the owner's folders)

The existing tools were extended, keeping their behavior for the six skills. Nothing about agents happens unless
the agents options are given; the skills destination and the agents destination are separate and explicit
(`~/.claude/skills` and `~/.claude/agents` are typical values, never defaults and never derived from each other).

| Tool | Interface for agents |
|---|---|
| `tools/install_skills.py` | `--agents-target <folder>` (an existing folder) with `--agents-source-root` (default: this checkout's `agents/`). Preview by default; `--apply` writes. Alone it manages only the agents; with `--target` both are planned and nothing is written if either is blocked. `--kind agents` with `--list-backups` or `--recover <id>` acts on the agents folder |
| `tools/doctor.py` | `--agents-installed-root <folder>` adds checks per agent: presence (lstat), structure (the validator) and, in compare mode, a SHA-256 comparison with `--agents-source-root` (default: this checkout's `agents/`). With `--installed-only` there is no source: the comparison is `not_applicable` and no integrity is claimed |
| `tools/validate_skills.py` | `--agents <folder>` validates exactly the seven files: frontmatter parses, only the fields these definitions use (`name`, `description`, `tools`, `disallowedTools`, `model`), name equal to the file name and `pmc-` prefix, no `Agent` tool, non-empty body. Without paths it validates only the agents; without `--agents` it is unchanged |

Rules that hold in all three: the inventory is the seven names in `validate_skills.AGENT_FILES`; no pattern is
expanded and the agents folder is never listed, so neighboring files (other agents, a team folder) are not read,
compared, adopted or changed. A symbolic link or junction is rejected before anything is read or written, in the
folder, the metadata, a file or a backup. Per file: new, adopt (identical, no record), identical, update (only if
unchanged since the last install, after a backup), conflict (never overwritten). Nothing is deleted, and a file
that is not in the inventory is not looked at. Metadata and backups live in `<agents folder>/.pmc-installer/`, with
a separate manifest (`"kind": "agents"`); backed-up agent files are stored as `.bak` so that a copy is never an
agent definition. The skills manifest keeps its earlier format and is not touched by an agents-only run.

Limits. The tests use temporary folders and fictitious agents only; the tools were then applied to the owner's agents folder
on 2026-11-06 (see above). A passing check means a file exists, parses, has the expected fields or matches a
hash; it says nothing about whether the client discovers the agent, how a model behaves with it, or its security.
In the it01 test copy (loaded with `--add-dir`), which contained a `.pmc-installer` folder, the client listed only the seven
agents; the same was not checked directly in `~/.claude/agents`. A manifest that
names a file outside the current inventory (for example from a future release) is invalid and blocks the run until
handled by hand. PyYAML is needed, and is never installed by these tools.

## Pending

- Confirm discovery of the agents straight from `~/.claude/agents` (the integration test loaded an identical copy with
  `--add-dir`), and that the client ignores the installer's hidden metadata folder there.
- Run sessions with `pmc-security`, `pmc-cybersecurity` (with an expressly authorized scope) and marketing generation, and repeat
  the team test with a blind reviewer to see whether delegation, file ownership, the two-specialist limit and the reports hold up;
  then measure consumption against a single executor.
- Decide whether a plugin is the distribution (the installer was applied to the owner's agents folder on 2026-11-06).
- Compare the single-executor and the delegated modes before saying anything about quality, speed, consumption,
  security or visual quality.
