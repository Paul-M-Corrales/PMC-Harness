# Analysis checklist

Use this while going through the hunk and function inventory. It guides what to
examine; it does not replace judgment, and it never involves running code.

## Inventory

1. List every changed hunk and every function, method or block it touches, per
   file, for staged, unstaged and (if read) untracked sets.
2. Mark each item as examined only after reading it with its surrounding code.
3. Before concluding, compare the list with what you marked. Anything unmarked
   is a coverage gap: report coverage as partial and name the item and the
   reason (size limit, unreadable, excluded by the sensitive-path filter, ...).

Finding a defect in one place says nothing about the others. Keep going until
the inventory is complete or you can name what is pending.

## Changed calculations

When a hunk changes arithmetic, indexing, counting, ranges, comparisons,
rounding, units, or loop and slice limits, work through the relevant boundaries
by reasoning with concrete small numbers, comparing the old and new behavior:

- Zero, empty and the smallest valid input.
- The first position or first element, and the last one.
- Exact multiples or exact equality (a value that lands precisely on a limit).
- The values immediately before and after each limit (one less, one more).
- Negative or out-of-range inputs, if the code can receive them.
- Integer versus floating-point division, rounding direction, overflow.

Write down the input, the old result and the new result when they differ. If
the new result is wrong for an input the code can plausibly receive, that is a
confirmed finding with that input as the failure scenario. If it depends on a
caller or requirement you cannot see, it is a doubt.

## Changed conditions and state

For changed conditions, check both branches and the equality case. For changed
state handling, check the first use, repeated use and the empty or reset state.

## Limits

Reasoning about boundaries can miss cases. A complete pass over the inventory
means coverage is complete; it does not mean every defect was found.
