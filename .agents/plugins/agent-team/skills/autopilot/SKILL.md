---
name: autopilot
description: Take one ticket from planning to a merged result with the team - senior plans and approves, junior builds, reviews and verifies, lead merges. Use when Archit hands over a single ticket or change to be delivered, or says autopilot.
argument-hint: "<ticket key or requirement>"
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# One ticket, start to finish

**Maintenance exception.** For agent-team maintenance and generated-only rollouts, the lead edits, verifies and merges directly without senior approval, review sessions or the ticket workflow. Run the source checks, inspect the diff, verify installer drift and confirm the landed result. Preserve required repository checks, access controls and permissions. Separate any application changes and apply the normal process to them. The delivery steps below apply to other work.


Run by the lead (`team-lead` skill). A stop point Archit named ends it there.

**0. Take it on.** Read the ticket and its claims, claim it, see what exists, and start at the first stage that is not done. An epic is for `batch-autopilot`.

| Stage | Who | Skill | Done when | Limit |
|---|---|---|---|---|
| 1 Plan | senior | `plan` | senior-approved brief or independently validated and senior-approved full plan | full validation up to 5 rounds, 3 amendments |
| 2 Build | junior, cloud; one owner per ticket | `implement` | all planned changes integrated, local checks pass | |
| 3 Verify | junior, cloud | `verify` | nothing fails, evidence written | 5 fix rounds; the same failure twice goes up |
| 4 Review | junior with reviewers | `review`, `resolve-review` | a round leaves nothing to fix | 5 rounds |
| 5 Hand over | junior | `ship`, author | pull request with hand-off | |
| 6 Approve | senior | `approve` | this exact commit approved, emulator check done if needed | 2 returns |
| 7 Merge | lead | `ship`, lead | merged and checked | 2 returns |

One senior session, one owning junior session and one PR per ticket by default. Only the owning junior may dispatch temporary implementation subagents for disjoint files. The junior integrates, tests and publishes the combined change. Keep fixes on that PR. A separate PR requires a verified independent release that unblocks another ticket and a reason recorded by the lead. Verify the integrated result and close only after merge and acceptance. For active tickets choose one existing junior to integrate. Preserve all branches, valid evidence and prior approvals. Other owners finish their current bounded change, hand off exact revisions and stop taking assignments. Preserve existing PRs where consolidation would lose reviewed work. Carry prior limits forward and never reset them by switching owners. Do not restart a gate for administrative changes.

Integrate before functional verification. During Build use cheap local checks. Reserve earlier integration checks for a concrete high-risk assumption, a required dependency handoff or a mandatory gate. The owning junior verifies the complete candidate in one coordinated pass. Consolidate findings before corrections and retain valid evidence.

The senior confirms receipt of changed instructions from the actual owner and compares the delivered revision with the acknowledged scope. Report any missing delta immediately. Keep the assignment through remaining eligible work.

**Between the stages**
- Record stage results, counters and next actions as work proceeds. Prepare fixtures, evidence, documentation and merge prerequisites in parallel. Start every action whose inputs are ready. Preserve required stage gates, claims and approvals. Never hold unrelated work for paperwork.
- A fix that changes behaviour, in any stage, runs the scenarios it touches again.
- The plan does not fit: the junior stops those steps and asks; the senior amends. Nobody works around a plan.
- A stage never passes because its limit is used up. `limits.md` says who is next.

**Decisions.** What the ticket, the plan or the repo's rules answer is decided by the team and noted. Only product decisions, a change of approach and what `handbook.md` reserves go to Archit, through the lead; the rest of the work goes on.

**The end.** Tell Archit: merged or where it stands, what it does for them, what was checked and what was not, and what they have to do, if anything. A few lines.

Route proposed owner gates to the lead for reconciliation with prior answers and delegated authority before pausing work.

## Delivery progress

Advance each acceptance criterion as soon as its inputs exist. Scheduling, ordinary bug fixes and additional regression evidence within approved scope, approach and required checks stay in implementation. Consolidate real departures and amend only the affected plan. Keep independent work running.

## Android ticket delivery

After every completed Android ticket, share a debug APK with Archit only after the senior verifies the exact APK against the landed revision and all required checks pass. Keep unverified builds internal, including previews. A build, signature or checksum alone cannot authorize delivery. Continue subsequent work in parallel unless an explicit requirement or a real dependency needs the APK. Never wait for installation or feedback unless Archit reserved that step.

Keep delivery assigned through the team lead after merge. Use the ship and verify skills for the landed revision. A packaging failure remains a tracked follow-up and does not waive required checks.

Follow team-lead supervision for delegated delivery. Register each assignment before dispatch, reconcile stalled sessions and run the supervision finish check before ending the turn. Release ready successors immediately, including after side questions.

Report meaningful progress at least every 10 minutes during active work, including long checks. Report results, blockers, approvals and handoffs immediately. Polling never resets the reporting deadline. Hand the verified result to the next owner immediately. Check stopped sessions and preserve unfinished work.
