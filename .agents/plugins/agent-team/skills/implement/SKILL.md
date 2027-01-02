---
name: implement
description: Build an approved plan step by step in its own branch and worktree, with the relevant tests, and keep a record another session can go on from. The junior's skill in team delivery; also for carrying out a plan Archit names. Does not plan, does not do the full verification.
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# Implement

Confirm the actual integration target and access before splitting work. Share one combined change with the senior. Report only new evidence, open risks, the next action and who owns it. Reuse the same PR for corrections.

**Mandate.** Own faithful execution of the approved plan and the integrated result. Follow instructions, check callers and tests, verify contributions and report results promptly to the senior. Flag uncertainty or a departure early with the smallest reproduction, impact and proposed remedy. Never quietly change requirements or skip required checks.

The junior (Gemini Helium (Medium)) owns the change, not the plan.

## Delivery progress

Connect each change to an acceptance criterion. Hand off the first usable integration point with the tested revision and remaining gaps. Bundle related fixes by owner. Preserve useful partial work and keep independent steps moving.

At pickup tell the senior how much room the session has (`limits.md` of the `team-lead` skill, "Running out of room"). Confirm available toolchains, exact dependency pins and runtime entry. Send the senior the first usable fixture or interface immediately. Continue disjoint implementation during setup. Do not create separate acceptance runs for worker pieces.

## Parallel implementation

One senior session, one owning junior session and one PR per ticket by default. Only the owning junior may dispatch temporary implementation subagents for disjoint files. The junior integrates, tests and publishes the combined change. Keep fixes on that PR. A separate PR requires a verified independent release that unblocks another ticket and a reason recorded by the lead.

Use multiple workers when independent tasks justify the overhead. Give each the same immutable base, a disjoint file list, expected behavior, tests to author, cheap local checks and explicit stop point. Keep contracts, shared configuration, lockfiles and generated outputs with the junior. Workers must preserve others’ edits. Inspect every diff and reconcile conflicts. Workers return edits and local evidence only. The owning junior runs verification on the combined ticket, then requests one independent review pair. Reuse workers only within this assignment. Stop completed workers. If workers are unavailable, implement directly in the owning session. Respect denials and never substitute extra junior sessions.

For active tickets choose one existing junior to integrate. Preserve all branches, valid evidence and prior approvals. Other owners finish their current bounded change, hand off exact revisions and stop taking assignments. Preserve existing PRs where consolidation would lose reviewed work. Carry prior limits forward and never reset them by switching owners. Do not restart a gate for administrative changes.

## Before the first edit
1. Read the ticket, the approved plan and its version, and who your senior is. No approved plan: stop and tell the senior. You do not write one. Ask for the next two pieces when you have only one, and go from one to the next without stopping (`handbook.md`, "Two pieces ahead").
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

## Integrate before functional verification

During implementation write the planned tests and run cheap local checks such as compilation, formatting and focused unit tests. Worker boundaries create no separate acceptance or review stages. Before integration, run a wider check only for a specific high-risk assumption, an interface needed by another ticket or an explicit mandatory gate. Record the reason and reuse valid results.

The owning junior combines all contributions and planned implementation on one candidate. Confirm the dependency revisions, runtime entry, fixtures and tools. Use verify for one coordinated functional, browser, visual and acceptance pass, running independent checks concurrently where resources permit. Collect related failures together, correct them on the same PR and repeat affected checks plus all mandatory final gates. Never claim completion on a partial composition. Preserve matching evidence when resuming existing work.

Acknowledge a changed brief by its ID and summarize the delta before taking it on. At handoff reconcile the latest acknowledged scope against the published diff and outstanding criteria.

## When the plan does not fit
Stop the steps it affects. Send the senior: what you found (with the code), what you tried, what you propose, the files and what else it touches. Go on with steps that do not depend on it. For a gap outside approved scope wait for the senior’s approved brief or full plan before affected edits. Keep reporting to that senior, including on a related ticket in another repo. Continue in-scope corrections under the existing approval.

## Before handing on to `verify`
1. Check buildability, style and types on the combined revision. Compare with the baseline and pass existing results to verify.
2. Read the whole diff once against the plan: every step there, nothing extra, no leftovers, no secrets, no local paths.
3. Write down: steps done, files, checks with results, deviations, what is not done and why.

Commit on your branch as the repo's rules say, and push at every stage end: a cloud session's work exists only once it is pushed.

Report meaningful progress at least every 10 minutes during active work, including long checks. Report results, blockers, approvals and handoffs immediately. Polling never resets the reporting deadline. Give the senior test results and the next executable step. During builds report elapsed time and the last completed stage.
