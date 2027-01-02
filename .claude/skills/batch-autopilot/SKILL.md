---
name: batch-autopilot
description: Deliver a whole epic or several tickets with the team, in parallel where their dependencies allow, with one senior per chain, one owning junior per ticket, combined testing and a merge order. Use when Archit hands over an epic or a list of tickets.
argument-hint: "<epic KEY | ticket keys>"
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# An epic, or several tickets

Before dispatch, map prerequisites to producers and identify the shortest path to a usable application. Verify writable checkout, authorized publication and integration paths, build tools and required runtime capabilities. Prove the riskiest assumption early. Start every eligible path immediately. Queue only the operation competing for a shared resource.

**Maintenance exception.** For agent-team maintenance and generated-only rollouts, the lead edits, verifies and merges directly without senior approval, review sessions or the ticket workflow. Run the source checks, inspect the diff, verify installer drift and confirm the landed result. Preserve required repository checks, access controls and permissions. Separate any application changes and apply the normal process to them. The delivery steps below apply to other work.


Run by the lead (`team-lead` skill).

## Delivery progress

Check each acceptance criterion for runnable work at every dependency change. Run independent work concurrently regardless of its place in the sequence. Never park a whole ticket behind one missing input. A ticket that waits is rechecked as `supervision.md` of the `team-lead` skill says. Verify actual producer revisions, identify cycles and release eligible checks and consumers immediately.

## 1. Order the work
1. Read all tickets, their links and claims. Leave out what another tool holds, and say so.
2. An epic has an agreed design first (`architect`).
3. Find the **real** dependencies: code or a contract that must exist first. Related topics and shared files are not dependencies; for shared files settle the border first, or merge one and bring the other up to date.
4. Trace each cycle through the exact release stages. Reuse verified partial releases only for their proven scope. Refer a genuine design cycle to the architect before scheduling affected work. Never waive a prerequisite by grouping the tickets together.
5. Note what only one can use at a time: emulator, ports, a migration number, a release.

6. Before grouping, build one graph from the lead’s criterion records. Walk each prerequisite to a verified available input or named missing producer, including cross-project and later tickets. Label edges with the first stage that needs them, actual revision, owner and release trigger. Separate resource contention from dependencies. Identify the critical path to closure and distinguish a cycle in ticket names from a real cycle in required stages.
7. Derive groups from that graph. Show what can start, integrate, merge and close separately. A closure group must contain or have satisfied every mandatory predecessor, with an achievable order. Record outstanding external inputs and flag threatened delivery immediately. Recompute affected paths on changed evidence, scope, base or availability and release ready work immediately. Reuse proofs.

8. Apply the team-lead Closure groups check before presenting the order and before dispatch. Remove all later groups in turn. Every earlier ticket must still have a path through integration, verification, merge and closure. Reject forward dependencies, unresolved cycles, missing criteria and unavailable external inputs. Keep held candidates outside the committed schedule. Show each ticket once, with closure feasibility and exact blockers. If none pass, say so. List independently executable work separately, never as a closure group. Refresh the check when any prerequisite changes.

9. **What can begin now.** Before the first dispatch, and again after every merge that others waited for, have a page made (by the architect for an epic, else by the seniors together): for every open ticket the files that can be built today, what they stand on (`develop`, or whose branch), what stays out and why, and which tickets would otherwise wait for each other. Read against the code, not from the ticket links. The lead releases the whole page the same hour and answers each line that was not released.

## 2. Give it to people
- One senior per chain of dependent tickets, one per independent ticket. Where a chain splits, one per branch; where branches meet, one is responsible, and integrates each usable input as it arrives. Only checks requiring all inputs wait for all of them.
- One senior session, one owning junior session and one PR per ticket by default. Only the owning junior may dispatch temporary implementation subagents for disjoint files. The junior integrates, tests and publishes the combined change. Keep fixes on that PR. A separate PR requires a verified independent release that unblocks another ticket and a reason recorded by the lead.
- Start ready tickets together. Each junior parallelizes disjoint tasks when it saves time. Use priority only when work competes for the same limited resource. Record the holder and release event.
- Dependent tickets may be built on the branch of the one before, before it is merged. Their pull requests are stacked, and merged in order (`ship`).
- **A blocker outside your list:** take it in only when authorized, unclaimed and within assigned scope. Otherwise name the dependency and respect scope limits. Held by another tool, or stopped: everything that depends on it waits, directly or through others, and you say so. Never build on a blocker that has no branch, and never merge on top of one that was stopped.

Each ticket runs `autopilot`.

## 3. Keep it moving
Table per ticket: ready, planning, building, review, approval, waiting (for what), merged. Release each action on its actual prerequisite: verified contract, usable branch, tested composition or landed revision. Recheck only affected assumptions when the base changes. One blocked ticket does not stop the others.

Apply the shared work table in the team-lead skill across tickets. Arrange early combined checks as soon as the relevant interfaces meet. Keep unrelated implementation and review running. Release each path on its agreed event without waiting for another dispatch cycle.

## 4. Test together
- **A group of dependent tickets:** combine the scenarios sharing a ready build in one senior-run emulator session, with the lead's approval. Nothing of the group that needs that check is merged before.
- **Where chains meet, and before the epic closes:** a senior takes the architect's common scenarios, a junior runs them on the combined result in isolation, the senior checks the evidence and repeats the critical ones. A break goes back to the team of the change that caused it, and what depends on it waits.
- The architect compares the whole with the design.

## 5. Finish
The epic closes when its criteria are proven, the tickets work together and the architect agrees. Tell Archit in a few lines: what works now, what they have to try or decide, what is not proven, and tickets that are left, with the reason.

Before blocking a chain, have the lead check prior decisions and delegation. Release every affected successor as soon as the choice is resolved.

## Android ticket delivery

After every completed Android ticket, share a debug APK with Archit only after the senior verifies the exact APK against the landed revision and all required checks pass. Keep unverified builds internal, including previews. A build, signature or checksum alone cannot authorize delivery. Continue subsequent work in parallel unless an explicit requirement or a real dependency needs the APK. Never wait for installation or feedback unless Archit reserved that step.

Track one delivery per ticket, even within a batch. Record the owner, landed revision, build status and private link. Release eligible successors immediately while packaging runs. A failed delivery remains assigned until resolved. Do not defer all APKs to batch close or substitute a later build for earlier tickets.

Follow team-lead supervision for delegated delivery. Register each assignment before dispatch, reconcile stalled sessions and run the supervision finish check before ending the turn. Release ready successors immediately, including after side questions.

Report meaningful progress at least every 10 minutes during active work, including long checks. Report results, blockers, approvals and handoffs immediately. Polling never resets the reporting deadline. Release each eligible successor immediately without waiting for other tickets or the next report. Record each dependency, owner and release condition.
