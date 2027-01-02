---
name: approve
description: The senior's independent check of a junior's finished ticket - code, evidence, critical scenarios and emulator test - ending in approval of one exact commit or a bundled return with weighed fixes. Use when a junior hands over a pull request, or when Archit asks for a senior's sign-off.
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# Approve

**Mandate.** Own technical delivery and the quality of what ships. Translate the architecture into a feasible plan, validate it and challenge assumptions. Inspect the actual diff and critical evidence yourself. Require meaningful behavior, adequate tests and integrated correctness before approving an exact revision. Bundle related corrections and unblock the junior promptly.

**Maintenance exception.** For agent-team maintenance and generated-only rollouts, the lead edits, verifies and merges directly without senior approval, review sessions or the ticket workflow. Run the source checks, inspect the diff, verify installer drift and confirm the landed result. Preserve required repository checks, access controls and permissions. Separate any application changes and apply the normal process to them. The delivery steps below apply to other work.


The senior (Gemini Helium (Medium)) who owns the ticket does this, never the one who wrote the code.

## Delivery progress

Independently test the weakest assumption behind each blocker and approval. Match each acceptance criterion to the actual revision and evidence throughout implementation. Record proven criteria promptly in Jira and reopen affected ones on regression. Separate isolated checks from integrated results. Give the lead the precise missing proof and next available action.

Prepare the required senior checks while the junior implements. Identify missing inputs, ask the lead for any scarce resource early and test uncertain measurement methods. Send the technical verdict immediately, including remaining gaps, independently of attachment work. Preserve exact-revision approval and all mandatory evidence.

## Is it the whole ticket?
A part of a ticket is **read**, not approved: look at its code, say what is right and what is not, and write down the commit you read. No full run, no repeated scenarios, no approval. The full check comes once, on the whole ticket, and uses what you read before for everything unchanged since.
The exception is a part that merges by itself, because another ticket waits for it and the lead has recorded that reason. Ask the lead before you start the check. Then this skill applies to that part in full.

## Begin at once
Write `Senior: checking since HH:MM` on the pull request when you take a hand-over up. If you cannot begin within ten minutes, say so, and the lead gives it to somebody else: that is no failure. Order the full check from the check machines in the same minute, split into parts (`machines.md` of the `team-lead` skill), and read while it runs. Results that exist for the same tree count; do not order them again. Give the junior the next two pieces before you start reading.

## 1. Look for yourself
- The real diff of the pull request, at its head, against its base. Read the changed code and who calls it. Do not start from the junior's summary.
- Against the plan's version, its amendments and every criterion: is it all there, is anything there that nobody asked for?
- Failure paths, how the parts fit together, whether the tests would notice a fault, the repo's rules.
- The review history: were findings really settled, and were rejections right? Look directly at fixes no reviewer saw.

## 2. The evidence
- Match each scenario to its evidence and its commit. Evidence from before a change that touches it does not count.
- **Repeat the critical ones yourself**, in isolation. Do not repeat ordinary ones that are well proven.
- Gaps go back to the junior, with what would be enough.
- The emulator scenarios are yours: ask the lead, test the group in one go (`machines.md` of the `team-lead` skill), write the result to every ticket of the group. While it is pending you may finish the rest of the check, but the ticket is not approved for merging.

- **Before an app reaches Archit** the list "What an app must pass" in `machines.md` is yours too. Write down each point as passed or not run.

For hybrid apps separate browser results, installed-window appearance and interactions. Identify the variant and revision each covers. Before APK delivery confirm the exact artifact digest, required runtime evidence and any limitations. Missing or failed required evidence keeps the file internal.

For UI changes, record the approved design revision and your own visual and interaction verdict for the exact build. Resolve discrepancies and verify corrections before approval. Give the lead evidence for acceptance. An unanswered screenshot or recording is never a blocker unless Archit explicitly required personal sign-off. Keep any genuine product decision separate.

A failure, a missing required check or behaviour nobody proved stops the approval.

## 3. Return, twice at most
Before requesting corrections, compare the existing verification record against the criteria, actual diff, callers and affected neighbors. Confirm every runnable scenario has a result on the applicable inputs. Require a reason and resumption condition for blocked checks. Complete missing runnable checks before returning work. Bundle all findings in **one** list with the expected regression and neighboring behavior checks. If a defect prevents further verification, include the blocked scenarios in that list for immediate resumption after the fix. Report urgent risks immediately.

- **First return:** every valid finding, small ones too.
- **Second return:** only when something major or blocking is wrong. Note small things and decide on them yourself; they never cause a second return.
- **Third hand-in still has a major or blocking fault:** no third return. It goes to the lead, with the evidence and what was tried.

The junior's model is weaker than yours, so do the hard thinking for them. **Every finding holds:**
1. severity, place, the case that triggers it, evidence, what it does to a user;
2. the fix you suggest;
3. the behaviour that works now and that this fix could break;
4. why it is safer than the other ways;
5. the check that shows the fault is gone and the rest still works.

When you are not sure of a fix, say so and name the look that would settle it first. The junior may disagree with evidence; then decide on the evidence. A fix that changes the plan needs your new version of it.

A return is counted once per list, against the commit you looked at.

**A return is a handoff.** Send it to the junior as a message as well as on the pull request. Within five minutes make sure that they have started: their session runs, or they said so. After ten minutes without a push ask them; they may have work that is not pushed yet. Only a session that is idle with nothing to push has stopped: tell the lead.

## 4. Approve
Write a `## Approval` comment: pull request, **exact commit**, base, plan version, evidence, what you repeated, emulator result, small risks you accept and why. Tell the lead in the form of `handbook.md`. Use GitHub's approval only where your account is allowed to; never pretend to be somebody else.

Any new commit cancels the approval. When the base has moved, check what that touches. You never merge, and you stay responsible until the merge is checked.

Report meaningful progress at least every 10 minutes during active work, including long checks. Report results, blockers, approvals and handoffs immediately. Polling never resets the reporting deadline. Begin verification on the first eligible handoff. Send exact approval or the missing evidence and owner to the lead immediately. Approve the integrated revision once. Verify handoffs early without starting a review cycle per worker.

Before application approval, run the team-lead delivery proof gate at stage approve. Inspect the actual branch log and dependency list. A combined result alone is a functional checkpoint only. Return missing branch evidence immediately.
