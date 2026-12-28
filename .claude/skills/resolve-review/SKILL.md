---
name: resolve-review
description: Work through review findings - judge each one in the code, fix the valid ones with the smallest safe change and a test, reject the others with evidence, and keep the history. For the junior after a review round or a senior's return, and for any review Archit wants acted on.
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# Resolve a review

## 1. Judge
The findings are the ones still `Open` in the latest round of the ticket's `## Review history`, the senior's or lead's return, or the review Archit points to.

Open every place that is cited and decide for yourself:

| Decision | When | Then |
|---|---|---|
| Fix | it is real in the code of now | fix it |
| Rejected | the code does something else, or it is intended and written down | give the evidence |
| Already there | it is real but not from this change and not made worse | list it as a follow-up |
| Needs the senior | the fix changes the plan, the scope or a public behaviour, or a rule stands against it | ask, with a proposal |

A suggestion is not an order. Ask of each fix, the senior's too: which behaviour could this break, and is there a safer way? When a suggested fix is wrong but the problem is real, choose the right fix and say so. Not agreeing is fine, with evidence.

Write the list before the first edit. Nothing disappears silently.

## 2. Fix
- Worst first. Fix the cause, with the smallest edit, and look for the same fault elsewhere in this change.
- A fix of behaviour gets a test that fails without it.
- Nothing that no finding asks for.
- A change of the plan waits for the senior's new version.

## 3. Check
Run what showed the finding, the tests around the change, and with `verify` the live scenarios whose files changed. Read your own fix once for what it may have broken.

## 4. Record
Per finding: fixed (files and functions touched, the check), rejected (evidence), follow-up, or waiting (for whom). Change each finding's state in its round: `Fixed`, `Rejected`, `Follow-up` or `Waiting`. The list of places the fixes touched is what the next round looks at, so a fix that is missing there goes unreviewed.

## The loop
New changes go back to `review`, until a round leaves nothing to fix, five rounds at most. Fixes to words, tests or docs alone need no further round. Only the junior's own rounds count here; returns from the senior or lead have their own count.

After the fifth round everything open, and every fix nobody reviewed, goes to the senior, who looks at it directly. There is no sixth round. Blockers, failed checks and missing required evidence are never waved through.
