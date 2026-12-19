# Severity scale

Severity says how bad a problem is if the failure scenario happens. It is
separate from the finding kind (`confirmed` or `doubt`), which says how well the
problem is established.

| Severity | Meaning | Typical examples |
|---|---|---|
| `critical` | Exploitable security flaw, data loss or corruption, or a failure that takes the system down, with a realistic trigger. | Hard-coded credential in the change, SQL built from untrusted input on a reachable path. |
| `high` | Wrong behavior on a common path, or a security weakness that needs some precondition. | Logic error that returns wrong results for normal input. |
| `medium` | Wrong behavior on an edge case, weakened defense, or a regression risk. | Off-by-one at a boundary, timing-unsafe comparison of a secret. |
| `low` | Minor defect, maintainability problem, or missing check with limited impact. | Misleading name, dead code, unhandled but unlikely input. |

Rules:

- Rate the failure scenario you described, not the worst case you can imagine.
- If you cannot describe a concrete scenario, the item is a doubt, not a
  finding. Doubts also carry a severity (the severity if the doubt is true).
- Style preferences are not findings unless they hide a defect.
- Do not inflate severity to compensate for low confidence. Use `doubt` for that.
