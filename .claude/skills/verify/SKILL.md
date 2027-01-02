---
name: verify
description: Prove that a change works by running the real thing - write scenarios from the criteria and the diff, run them in isolation, keep evidence, and report pass, fail or blocked. The junior does everything that works in the cloud, the senior the critical checks and everything on an emulator. Also when Archit asks to verify or test something live. Does not fix code.
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# Verify

Before the expensive integrated run compare the candidate with the intended landing base, pending predecessor changes, dependency pins and required runtime inputs. Resolve missing imports and known conflicts first. Run independent checks immediately. If the base moves, identify affected inputs and reuse matching results. Never substitute a combined run for a mandatory clean branch gate.

Separate component, integrated and acceptance evidence. Confirm the production entry point before running a journey. Record revision, dependency versions, fixture or real runtime and criteria exercised. Reuse matching evidence across handoffs and invalidate affected results when inputs change. Preserve mandatory final checks.

**Mandate.** Own faithful execution of the approved plan and the integrated result. Follow instructions, check callers and tests, verify contributions and report results promptly to the senior. Flag uncertainty or a departure early with the smallest reproduction, impact and proposed remedy. Never quietly change requirements or skip required checks.

Reading code or a passing unit test does not prove what a user sees. This does.

## Delivery progress

For each acceptance criterion record the exact tested inputs, result and remaining gap as evidence becomes available. Reuse matching evidence. Run the smallest discriminating check first and reserve full gates for required milestones or affected changes. Never repeat an unchanged check without new evidence or a documented transient failure.

While implementation proceeds, the senior prepares scarce environments, tools, fixtures and observation methods with the junior. Smoke-test uncertain setup in isolation with synthetic data. Confirm it can distinguish the required states. Keep full functional verification on the integrated candidate. Never mistake a probe for acceptance.

## 1. Scenarios, before anything runs
From the criteria **and** from what the diff really changed. Per scenario: an id, what it proves, the steps, the expected result, the files it covers, where it runs, whether it is critical.

Cover: the normal way through the real entrance; empty, broken, very long, repeated and simultaneous input; refusal, missing services, interruption and restart; data written by an older version; neighbours that share the changed code; logs without errors.

**Critical** are: loss or damage of data, access and secrets, deleting, migrations, sync, and money. The senior repeats those.

Size it to the change: for a small one, one normal scenario per criterion, the edges that apply, and one neighbour.

Tests that stay in the repo go where a fault would be silent or costly. Keep the whole suite quick. Rules for syncing or merging are first proven with a small model that is run with random orders.

Use the integrated candidate for one coordinated pass. During implementation limit early checks to cheap local checks, a concrete high-risk assumption, a necessary dependency handoff or a mandatory gate. Record the base, input commits, environment, result and remaining gaps. Changed inputs invalidate affected evidence. Keep exploratory measurements separate from acceptance criteria. Run the complete required suite on the final candidate and confirm the merged result under the ship skill.

## 2. Isolation
- Note what exists: containers, ports, `git status`.
- Use throwaway data, folders, containers and ports with names of your own, set by configuration and never by editing real files.
- Print the resolved paths, ports and names and check that they are the throwaway ones **before** the first run. When you cannot be sure, do not run it: BLOCKED.
- Never real data, real services, real keys, or an unassigned container, emulator or device.
- Helper scripts stay outside the source tree and take their targets as arguments.

## 3. Run
- Builds and tests run in the cloud; the laptop takes only what needs it, through `lane.sh` (`machines.md` of the `team-lead` skill). Split a long run over machines, and never run a suite again on a tree where it is green.
- Use the app's real interface: browser, HTTP, command line. For a library, its public interface.
- Every block of results starts with the commit it ran on (`git rev-parse HEAD`). For work that is not committed yet, also the changed files with their `git hash-object`.
- Keep per scenario: steps, expected, seen, and the evidence (output, answer, picture, stored rows), without private content.
- PASS only with evidence you saw. FAIL with the shortest way to show it. BLOCKED with the reason, for example `emulator: pending`.
- Look into the logs after each group: a good screen can hide an error.
- Something surprising: once more, then say that it varies.
- Expected something wrong? Do not edit the expectation. Mark the scenario as replaced, give the reason with the requirement's words, and add a new one.

## 4. Failures

Before proposing a fix or treating a finding as blocking, check the approved plan, acceptance criteria and recorded product and architecture decisions. An accepted limitation stays accepted. If intent is unclear or new evidence materially changes the understood impact, give the senior the decision reference and the new evidence. The senior decides within scope and may consult the architect as needed. Continue unaffected checks. Record optional improvements separately without blocking delivery. Never add acceptance criteria, expand scope, reopen planning or waive required checks on your own.

Only for a verification fix that changes a performance-sensitive path, assess how the proposed correction changes work and memory at expected sizes and relevant worst cases. After the combined fix, start with a cheap smoke check of the defect, a neighboring behavior and a representative workload before expensive checks. Reuse equivalent results. If it fails, diagnose and consolidate independent findings before another correction. A slowdown alone creates no new threshold. Keep the approved plan and existing gates.

Report failures promptly and continue every independent runnable scenario in the agreed scope before changing product code. Include affected callers, neighboring behavior and applicable visual and interaction states. Combine junior and senior results in the existing verification record. Mark each scenario passed, failed or blocked with the exact blocker and resumption condition. A blocked scenario need not delay unrelated corrections. If a fault blocks the remaining checks, bundle all known findings, fix the prerequisite and resume those checks immediately. Stop unsafe execution and escalate at once.

Say which it is: fault in the change, in the helper script, in the environment, or a wrong expectation. The junior fixes only the first in the code, with a cause found by reading. At most five fix rounds per ticket, and two identical failures in a row go to the senior at once.

After a correction rerun failures, newly unblocked checks and scenarios affected by changed files, dependencies or behavior. Include neighbors that use the changed path even when their own files are unchanged. Add regression cases for the failure and plausible side effects. Carry forward only demonstrably unaffected evidence and say why.

Write every fix made here into the ticket's `## Review history` as `Verification fix`, with the files and functions. From review round 2 on, reviewers look only at what is listed there.

## 5. Emulator (senior only)
The lead launches and stops the dedicated instance. The senior tests only the handed-off serial within the approved slot, one combined run per group of dependent tickets, by the rules in `machines.md` of the `team-lead` skill. Without one the scenarios stay BLOCKED as pending and the merge waits.

## Visual and interaction evidence
The senior compares the running build with the approved design at the affected sizes, themes and states. Inspect screenshots or recordings and exercise relevant controls, navigation, keyboard, gestures and accessibility behavior. A picture alone cannot prove an interaction. Record the revision, environment, expected and observed behavior, discrepancies and untested cases. Send defects to the junior and verify the correction. Never transfer missing checks to Archit or claim physical-device results from an emulator.

## 6. Finish
Remove everything you made and compare with the first note. Report: verdict, counts, each fail and blocked with its reason, what stays unproven, and where the evidence is. In a ticket: `## Verification` comments, evidence in words, since others cannot open local files.

When an installed app hosts web content, compare the whole installed window against the approved design, including native bars, insets, duplicate headings and keyboard overlap. Check the actual delivery variant. Keep capture protection enabled. When captures are protected, inspect the view hierarchy and bounds with synthetic data. Record what remains unproven. Browser or trial evidence cannot establish installed-app conformity.

## Android ticket delivery

After every completed Android ticket, share a debug APK with Archit only after the senior verifies the exact APK against the landed revision and all required checks pass. Keep unverified builds internal, including previews. A build, signature or checksum alone cannot authorize delivery. Continue subsequent work in parallel unless an explicit requirement or a real dependency needs the APK. Never wait for installation or feedback unless Archit reserved that step.

Verify the file from the landed revision, debug signature, application ID, minimum Android version, supported ABIs and SHA-256. Confirm the link or attachment resolves to that file. Distinguish phone builds from emulator-only builds. Flag conflicts with installed app identities and never advise deleting user data. Record actual checks and any untested device behavior. Existing required acceptance gates still apply.

Record the mandatory repository gate on a clean checkout of the PR head separately from combined functional verification. Run independent checks concurrently where resources permit. Include the exact tested revisions, command, result and evidence reference for the team-lead delivery proof. Reuse equivalent results. Never substitute a combined tree for the branch.
