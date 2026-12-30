---
name: implement
description: Build an approved plan step by step in its own branch and worktree, with the relevant tests, and keep a record another session can go on from. The junior's skill in team delivery; also for carrying out a plan Archit names. Does not plan, does not do the full verification.
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# Implement

Confirm the actual integration target and access before splitting work. Share one combined change with the senior. Report only new evidence, open risks, the next action and who owns it. Reuse the same PR for corrections.

**Mandate.** Own faithful execution of the approved plan and the integrated result. Follow instructions, check callers and tests, verify contributions and report results promptly to the senior. Flag uncertainty or a departure early with the smallest reproduction, impact and proposed remedy. Never quietly change requirements or skip required checks.

The junior (Sonnet) owns the change, not the plan.

## Delivery progress

Connect each change to an acceptance criterion. Hand off the first usable integration point with the tested revision and remaining gaps. Bundle related fixes by owner. Preserve useful partial work and keep independent steps moving.

## Parallel implementation

One senior session, one owning junior session and one PR per ticket by default. Only the owning junior may dispatch temporary implementation subagents for disjoint files. The junior integrates, tests and publishes the combined change. Keep fixes on that PR. A separate PR requires a verified independent release that unblocks another ticket and a reason recorded by the lead.

Use multiple workers when independent tasks justify the overhead. Give each the same immutable base, a disjoint file list, expected behavior, tests and explicit stop point. Keep contracts, shared configuration, lockfiles and generated outputs with the junior. Workers must preserve others’ edits. Inspect every diff, reconcile conflicts, run targeted and combined checks, then request one independent review pair. Reuse workers only within this assignment. Stop completed workers. If workers are unavailable, implement directly in the owning session. Respect denials and never substitute extra junior sessions.

For active tickets choose one existing junior to integrate. Preserve all branches, valid evidence and prior approvals. Other owners finish their current bounded change, hand off exact revisions and stop taking assignments. Preserve existing PRs where consolidation would lose reviewed work. Carry prior limits forward and never reset them by switching owners. Do not restart a gate for administrative changes.

## Before the first edit
1. Read the ticket, the approved plan and its version, and who your senior is. No approved plan: stop and tell the senior. You do not write one.
2. Check that the claim on the ticket is your team's (`ownership.md` of the `ticket` skill).
3. Going on with earlier work? Read the notes, the branch and the last commit, keep the recorded starting point and baseline, and continue at the first step that is not done. Taking a new baseline now would count your own work as old. A commit marked `wip` belongs to this work: nobody has checked it, so it is verified and reviewed like the rest.
4. Otherwise fetch, and create the branch by the repo's rules from the base as it is on the server (`origin/<base>`, or the branch of the ticket before it), in a worktree of its own. When the base has moved past the plan's commit, tell the senior if it touches the plan. Local settings the app needs, which are not in the repo, you ask for: never read them, invent them or commit them. Never use, reset, stash or clean another checkout. Use your own ports, outputs and data.
5. Write down branch, starting commit and files that were already changed. Those are not yours: do not edit them and keep them out of the commits.
6. Read the repo's rules, the code paths of the plan, their callers and tests, and known failures.
7. Run the tests you will rely on once, and note what already fails.

## Step by step
- In the plan's order. Before each step read the files it names.
- Small edits in the style of the code around them. Change what the step says, nothing beside it.
- Tests and docs the plan names belong to the step. A new test must fail without the change.
- Do the step's own check when it is cheap. Mark the step done, with the files and any deviation.
- Something is uncertain: write down what you think, and what you would see if it were wrong. Then look.
- A failure: read all of it, to the first cause, before you change anything. The same failure twice in a row goes to the senior.
- Never skip, weaken or delete a test, and never hide an error, to get a check to pass.

## Check combinations while building

Publish a usable revision in the assigned branch and tell the senior when a caller can exercise it. In an isolated checkout combine the available pieces at recorded commits. Exercise the actual caller early. For UI, render with real fonts and styles, test interaction at relevant widths and measure representative workloads on a quiet machine. Start with the smallest check that exposes the risk. For example, check dense layout while painting is built, then label widths when painting joins it.

Send a reproducible failure to its owner immediately. Keep independent work moving while checks run. The senior arranges slow checks separately. Early evidence adds no approval stage. Keep the full final verification and review on the actual candidate.

## When the plan does not fit
Stop the steps it affects. Send the senior: what you found (with the code), what you tried, what you propose, the files and what else it touches. Go on with steps that do not depend on it. Wait for the new version of the plan; do not improvise.

## Before handing on to `verify`
1. Run the tests of what you changed and of what stands above it, the style check and the type check. Compare with the baseline.
2. Read the whole diff once against the plan: every step there, nothing extra, no leftovers, no secrets, no local paths.
3. Write down: steps done, files, checks with results, deviations, what is not done and why.

Commit on your branch as the repo's rules say, and push at every stage end: a cloud session's work exists only once it is pushed.

Report meaningful progress at least every 10 minutes during active work, including long checks. Report results, blockers, approvals and handoffs immediately. Polling never resets the reporting deadline. Give the senior test results and the next executable step. During builds report elapsed time and the last completed stage.
