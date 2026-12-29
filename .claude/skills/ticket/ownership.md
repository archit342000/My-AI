# Who holds a ticket

Several tools (Claude, Codex, later others) and many sessions work from the same Jira. A ticket belongs to **one tool at a time, senior and junior together**.

## The record
Claims are comments, one per claim. Its holder edits it in place; nobody else ever does. Comments keep their order, so two claims at the same moment can be told apart.

```text
## Claim
Tool: Claude | Codex | Gemini
State: active | released | done
Lead: <session name>   Senior: <session name, or "helper of the lead">   Junior: <session name or none yet>
Stage: planning | ready to build | building | review | approval | merge
Branch: <name> at <commit>   Pull request: <link or none>
Plan: version <n>, approved by <role>, base <commit> | draft | none
Limits used: plan <n>/5, amendments <n>/3, review <n>/5, fixes <n>/5, senior returns <n>/2, lead returns <n>/2
Escalations: <none, or: exchanges with the architect <n>/2, architecture attempts <n>/2, independent assessment <n>/1, and what about>
Pieces: <only when the plan splits the ticket, one line each: piece, junior, branch at commit, pull request, stage, review <n>/5, fixes <n>/5>
Updated: <date and time>
Next: <one line>
```

The ticket is held by the **oldest claim that is still active**. The holder edits its own claim at every hand-over and at least once per working session.

## Before any work on a ticket
1. Read all claims.
2. **An active claim of another tool, or of a team that is still working:** leave the ticket alone. Do not plan it, comment on its plan, push to its branch or review it, unless its holder or Archit asks.
3. **None active:** add yours, then read the claims again. If an older active claim is there now, set yours to `released` and stop. Only then start.
4. Reading a ticket needs no claim.

A session without Jira (some cloud sessions) does not claim by itself: its lead holds the claim and writes for it.

## Going on after a crash or a new session
The same tool goes on with its own claim, without asking, when its session has ended: check that no other session of the team still works on the ticket (session list, new commits), read the claim, the ticket and the branch, put the new session names and the time into the **same** claim, and continue at the first stage that is not done. Do not add a second claim, and do not start the limits again.

## Another tool's claim that has gone quiet
Never just take it. The lead looks at the branch, the pull request and, where it can, the session. Recent commits or an open discussion mean it is alive. Nothing for a day and no live session: ask Archit in one sentence. On their yes, add a comment that says so, and claim.

## What is already there
| You find | You do |
|---|---|
| An approved plan, whichever tool wrote it | Use it. The senior compares it with the code of today: paths, symbols, dependencies, decisions made since. Only what no longer fits is changed and validated. Never plan again from the start because another tool wrote it. |
| A plan marked draft | Finish it with the validation rounds that are left. Read its validation log first. |
| An approved plan with later changes nobody validated | Validate those changes before anybody builds. |
| Commits without a pull request | Read them against the plan, check them, and go on from there. |
| A pull request | Go on with the stage it is in. |

## Stopping, or handing over
A tool that stops (a usage limit, the end of its day, Archit's word) leaves a ticket another one can pick up:
1. Push the branch. Work that is not finished is a commit marked `wip`. The starting commit in the ticket stays the one before the ticket's first commit, so that the `wip` commit is verified and reviewed too.
2. Set the claim to `released`, with stage, branch, commit, limits used, and in `Next:` what is done, what is left and what was tried without success.
3. End its own sessions on that ticket.

Whoever takes over keeps the limits: a new tool does not get new rounds. When the work is merged, set the claim to `done`.
