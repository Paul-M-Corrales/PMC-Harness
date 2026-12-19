# Report format

Write the report in the user's language. Keep it short: one line per item where
possible. Keep commands, paths and identifiers verbatim. Do not include secrets,
cookies or personal data.

```markdown
## QA report: <short title>

**Scope:** <URL (loopback only)> - <flow in one sentence> - <date/time>
**Tool and environment:** Agent Browser <version>, <Chrome version>, <OS>.
Session `<name>`. Browser profile: <separate: evidence> | <not verified: why>.

### Checks
| # | Step / expectation | Expected | Observed | Method | Result |
|---|---|---|---|---|---|
| 1 | <what> | <value> | <value> | DOM / interaction | pass / fail / not verified |

Method is one of: DOM, interaction, visual. Result is `pass`, `fail` or
`not verified`. A visual observation never turns a check into `pass` by itself
if the expectation was about behavior.

### Errors found
<Page errors and console output as returned, or "none returned". Add: an empty
result does not rule out errors (for example failed HTTP requests).>

### Screenshots
- Result: `<path>` - SHA-256 `<hash>` - taken after the expected assertion was
  checked - <what it shows, one moment>
- Diagnostic: `<path>` - SHA-256 `<hash>` - diagnostic, not evidence of success

### Visual observations
<What you saw, if you could view the image, labeled as an observation. If you
could not view images: "Visual inspection pending.">

### Not verified
<Everything not checked: other steps, states, browsers, sizes, backend effects,
external requests, accessibility beyond what was read.>

### Resource cleanup
- Browser session `<name>`: closed / could not close (why).
- Processes created by this run: <gone / remaining PIDs>.
- Servers: <not started or stopped by this run / started and stopped by PID N>.
- Left in place for review: <output folder>.

### Limitations
- A local URL does not guarantee the backend is a test system, and the page can
  make requests to external hosts.
- Interactions may have changed application data: <what was done, with which
  data>.
- Tool tested only on Windows with Chrome and Agent Browser 0.41.2. The skill had
  one basic run with a model in Claude Code, with reported issues; that is not a
  general validation and shows no quality improvement. Not verified with Codex.
```

## Rules

- Separate what was **verified by DOM or interaction**, what was **observed
  visually**, and what was **not verified**.
- A successful exit code is not a check. Report the observed application value.
- A failed check is reported as `fail` with the observed value. Do not retry it
  to make it pass, and do not leave it out.
- If the profile separation could not be verified, say it is a block, list what
  was closed, and mark the flow checks as `not verified` because no interaction
  was done.
- If a command failed with an argument or usage error, report it as an
  **execution failure** (not an application failure), say the flow was stopped
  and cleaned up, and mark the dependent checks `not verified`.
- If the session could not view images, say visual inspection is pending.
- If a navigation left the loopback scope, say where and that the flow was
  stopped.
