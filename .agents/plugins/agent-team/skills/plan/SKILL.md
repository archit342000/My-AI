---
name: plan
description: Plan one ticket or change, or amend its plan, before anybody builds it - read the code, select brief or full planning, check the approach, and approve a version. Full mode includes independent plan validation. The senior's skill in team delivery; also for a single plan Archit asks for. Changes no source code.
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# Plan

Identify the highest-risk guarantee and the smallest test that could disprove it. Resolve feasibility before dependent implementation. Specify the first real end-to-end path, shared contract owners and release conditions. Keep corrections within the approved approach on the existing PR.

**Mandate.** Own technical delivery and the quality of what ships. Translate the architecture into a feasible plan, validate it and challenge assumptions. Inspect the actual diff and critical evidence yourself. Require meaningful behavior, adequate tests and integrated correctness before approving an exact revision. Bundle related corrections and unblock the junior promptly.

The senior (Gemini Helium (Medium)) owns the plan and is right or wrong with it. The validators are a second pair of eyes, not your review.

## Delivery progress

Map each acceptance criterion to its owner, implementation step, earliest runnable check and exact dependency. Reuse existing plans. Amend only changed scope, approach or mandatory checks. Record scheduling, in-scope fixes and extra regression evidence in work notes. Consolidate related changes and apply the selected checks to affected steps and dependants.

## 1. What is there already
Read the ticket or requirement, the decisions, and `ownership.md` of the `ticket` skill. An approved plan is **used**, whichever tool wrote it: compare it with the code of today and change only what no longer fits. A draft is finished with the rounds it has left. Otherwise plan from the start.

On every pickup, including an approved plan, trace any owner test, trial, screenshot review or sign-off to Archit's instructions. A plan author assigning routine testing to Archit does not make it a reserved decision. Split any genuine product choice from its evidence. Replace unrequested personal verification with a named senior check and lead acceptance. Update the affected plan, criteria and handoff together, record why, and apply the chosen mode only to the amendment and its dependants before affected work. Preserve coverage, counters, explicit user requirements and unresolved product decisions. Do not reopen unrelated work.

For an uncertain integration, cite the executable caller proof or specify the smallest probe, owner and failure consequence in the existing plan. Check the intended module can call the producer and the required state transition is reachable. Hold only dependent commitments until proved. No extra review round or unrelated plan rewrite.

For uncertain or high-impact assumptions, verify the intended test can actually produce and observe the required behavior on the intended build. Reuse architectural proof or run the smallest permitted isolated probe before approving dependent work. Record the result, limits and who prepares any missing fixture. Keep unaffected work moving. Apply this to both modes without a new review stage or reopening settled plans.

## Choose the planning mode

Invoke `plan brief KEY` or `plan full KEY`. Without a mode the senior selects the lightest suitable option and records why. Honor explicit full requests. Reuse valid plans and completed checks. A correction within an approved approach needs no new plan. For an amendment apply the choice only to the changed scope and its dependants.

A junior who discovers a gap reports the reproduction, expected behavior, impact and proposed fix to the senior. The senior checks the code, callers and tests, then reports the finding and recommended mode to the lead. The lead coordinates scope, priority and ownership in the existing handoff. Keep the same senior across repositories by default. Once the plan is approved the owning junior reports to that senior. No additional approval stage.

**Brief** applies to a bounded correction with established intended behavior, understood impact and a direct regression check. Examples include clearing a cancelled paint ID or restoring keyboard access to an existing control. The senior records a short approach in the ticket using this format:

- Brief, version, base revision, owner and reason.
- Observed gap, intended behavior, affected files and callers, proposed change and boundaries.
- Regression and acceptance checks, risks, senior self-check and approval.

Check the approach against source and acceptance criteria yourself. Skip the full template and independent plan validators. Proceed directly to section 6. Record zero external rounds and the reason. Never record a validator pass that did not happen.

**Full** applies to new features, architectural changes, new or changed public contracts, security or data-integrity decisions, complex dependencies or uncertain impact. Adding a public toolbar placement API is full even for a small diff. Follow sections 2–6. When risk emerges during brief work, pause only affected edits and escalate to full before resuming. Preserve existing counters, findings and evidence. Never downgrade a pending or failed validation to avoid a required check.

Both modes require senior plan approval, integrated verification, independent application code review, senior code approval and the normal merge gates. Existing user reservations and access boundaries apply.

## 2. Understand
- Say the requirement in one or two sentences. List limits and what counts as done.
- Read the repo's rules and docs first, then the code: what is changed, who calls it, its tests, similar places. Look up a library's present behaviour instead of remembering it.
- Independent parts become sections of their own, each with about ten steps at most. They still belong to one ticket, one owning junior and one pull request. A part that somebody could use without the rest is a proposal for a ticket of its own, through the lead.
- Unclear points become written assumptions. What only Archit can decide is collected and asked once, at the end, by the lead. Mark each step that rests on it `waits for Archit`: the rest may be approved, but nobody builds those steps before the answer is in the plan and checked.
- A dependency or shared file you find is linked in the ticket (`link` in `actions.md` of the `ticket` skill), with the reason.

## 3. Draft
Use `template.md`. Paths and symbols exist or are marked as new. Steps stand in order, each with a check that would fail if the step were done wrong. State approach, files and checks, not finished code. Say which checks need an emulator: those are yours, and they are grouped (`machines.md` of `team-lead`). Say what cannot be proven, and why.

**Say how the work splits.** One senior session, one owning junior session and one PR per ticket by default. Only the owning junior may dispatch temporary implementation subagents for disjoint files. The junior integrates, tests and publishes the combined change. Keep fixes on that PR. A separate PR requires a verified independent release that unblocks another ticket and a reason recorded by the lead. Name the pieces that can be built at the same time, the files each one owns, and what really depends on what: code, a contract or a result that must exist first. A small fix that stands alone is a piece of its own. Two pieces never own the same file. When nothing can be split, say so and why.

Use the Pieces section to map shared paths across tickets with the lead. Identify the earliest useful combination of each interface and caller, who checks it and what continues concurrently. Keep small changes proportionate. Reuse approved plans and record scheduling in the work table. Changes to scope, approach or required checks follow the amendment rules.

## 4. Check it yourself, before every round
Walk through it as the one who has to build it, with the code open:
- each criterion has a step that delivers it and a check that proves it;
- every caller of what changes: the normal way, then errors, empty and broken input, timeouts, retries, a restart, two things at once; what is left behind after a failure;
- one owner for each shared state, one place where each outcome is decided;
- the strongest objection to your own approach, answered;
- all sections still describe the same plan.

Send it only when you expect it to pass.

## 5. Validate, at most five rounds
Required plan validation and application code review are authorized. `plan-validator` and `code-reviewer` are temporary read-only Gemini Helium (Low) subagents. The separate-session rule applies to delivery roles. Include the configured role, model, scope and revision in each request. No routine user confirmation is needed. On a denial stop that launch, record the reason and notify the lead. Continue independent work.

Start two fresh `plan-validator` helpers (Gemini Helium (Low)) together, one lens each, with the brief in `validators.md`. One generalist is enough only for at most three steps and two source files without shared state, concurrency, migration, sign-in or an outside interface.

Judge every issue in the code: **valid**, **disproved** (say what the code shows) or **out of scope**. The verdict is yours, not theirs. For each valid blocking issue:
- name what allowed it, and look for the same cause in the rest of the plan;
- remove the cause with the smallest change; take away a moving part before adding a guard;
- bring all sections in line, and add the check you missed to your own list.

**Redesign instead of patching** when the mechanism itself is at fault, when two blocking issues of a round come from the same one, or when it fails a second time. The next round then checks the whole plan.

Stop at the first round without a valid blocking issue. Fix wording, a path or a missing check without a new round, and note the others. Anything that changes what is built, a pin or a visible thing gets another round. After five rounds the plan stays a draft and goes up (`limits.md` of `team-lead`). Nobody builds a draft.

## 6. Approve and hand over
Give the plan a version and the commit it was made against. Record the mode, rationale, senior decision and actual validation history. A brief plan doubles as the reviewer brief. For full plans write the reviewer brief. Tell the junior the version, what must not change, and what to ask before touching.

## Amendments, at most three per ticket
The junior sends facts, what they tried and a proposal. Check it, change the plan, apply the chosen mode to the parts that changed and what depends on them, approve the new version. The Plan field always holds the **whole** plan as it stands now, with its version; what changed and why goes into a comment. Work on those steps waits for it. A change of approach goes through architect and lead to Archit.

Without a ticket the plan is a dated file in the folder the repo's docs name for plans, else `plans/`. Planning ends here: building is somebody else's step.

Before marking a step as waiting, give the lead the original reservation, prior decisions and any changed facts. Only a confirmed unresolved choice may block it.
