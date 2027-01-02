---
name: ship
description: Two parts - the author commits, pushes and opens a pull request with a hand-off; the team lead merges an approved one and checks the result. Use when asked to commit, push, open a pull request or ship, and by the lead to merge approved work.
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# Ship

**Maintenance exception.** For agent-team maintenance and generated-only rollouts, the lead edits, verifies and merges directly without senior approval, review sessions or the ticket workflow. Run the source checks, inspect the diff, verify installer drift and confirm the landed result. Preserve required repository checks, access controls and permissions. Separate any application changes and apply the normal process to them. The delivery steps below apply to other work.


Coordinate landing order with the lead before the expensive gate. Include imminent required predecessors in the agreed test base when possible. Check branch ancestry, conflict status and changed build inputs again at merge. Preserve exact-head approval, repository checks and any required reruns. Do not hold independent releases for speculative changes.

## Author (junior, or whoever Archit asked to ship)
1. **What goes in.** Read `git status` and the whole diff. Only files of this work: no files that were already changed before, no build output, notes, evidence, local settings or secrets. When it is unclear whose a file is, leave it out and say so. Never discard somebody's work.
2. **Checks.** Run what the repo requires (`./check` or its documented commands) on the final content. Do not commit work this change broke.
3. **Commit** by the repo's rules, on the ticket's branch, with paths named one by one. One purpose per commit. The message says why when that is not obvious.
4. **Push** after fetching the base and checking that it still merges. A conflict goes to the senior. When the network fails, try again up to four times with growing pauses. A push that is refused goes to the senior. No force push, no `--no-verify`.
5. **Pull request:** one per ticket by default, with fixes on the same PR, against the branch the plan names. A dependent ticket goes onto the branch of the one before it, and says so. Use the repo's template. It holds:
   - what and why, the ticket, the plan's version
   - what changed, in groups
   - checks with results, scenarios with evidence in words, **what is not proven**, `emulator: pending` where one is needed
   - review rounds and what is still open
   - risks and the way back
   - the hand-off in the form of `handbook.md` (`team-lead`), with the commit
6. Tell the senior. In the cloud the pull request is that message. Stuck before it is ready? Push, open it as a draft with the question at the top.

Never approve or merge your own work. In a public repo leave out laptop paths and anything private.

Prepare the PR description, evidence links, dependency order and merge checks while verification runs. Keep pending results explicitly pending. Report the technical handoff before a slow upload and track missing artifacts with an owner. Required attachments still gate the relevant acceptance. Recheck mutable merge conditions at the exact approved head, merge immediately when eligible, then verify landing and update the ticket.

## Lead
**Before merging**, from the records:
- The work was asked for, and no stop point of Archit's is in the way.
- Dependencies are merged. The design is agreed when there is an epic. The plan is approved, amendments too.
- Reviews are clean or settled. Evidence is there. The emulator check is done where one is required.
- The senior approved **this commit**. The base has not moved in a way that matters. No conflicts, no open discussions, the required checks pass.

A gap goes to whoever owns it. A new commit needs a new approval.

**Merge** the way the repo does it, against the expected commit. Follow its protections. Check that it is merged and note the resulting commit. A queued merge is not merged.

**Stacked pull requests:** merge them in order. As soon as one is merged, point the next one at the branch it was merged into, before anybody deletes the merged branch: GitHub may otherwise close it. After a squash merge the next branch first takes in the new base with a merge commit, never a rebase. That is a new commit, so the senior approves it again. Some repos wait for a word of Archit's before a merge or release: follow what the repo says.

For UI changes, confirm the senior's comparison and the lead's acceptance are recorded. Provide requested artifacts and retain required evidence. Screenshots and recordings are optional for Archit to view. Never wait for acknowledgment to merge or close unless he explicitly required it. Keep unresolved product decisions and missing required checks open. Report the result, limitations and any actual decision needed.

**After merging**
1. The same team checks the affected path on the merged result; results that still apply may be used.
2. Write it to the ticket, set the claim to `done`, tick proven criteria, close the ticket. With pieces: only once the last one is merged. Then release what was waiting, with the new base.
3. **Something broke:** hold what depends on it, note the commit and what it does, and give it to the same senior and junior. Prefer a small, reviewed fix. For serious damage consider a reviewed revert, when it stands alone and the data allows it. Normal approval applies. Never rewrite shared history. Go on only when the repair is checked.
4. Remove only worktrees the team made, that are clean and merged. Branches stay until Archit agrees to delete them.

## Android ticket delivery

After every completed Android ticket, share a debug APK with Archit only after the senior verifies the exact APK against the landed revision and all required checks pass. Keep unverified builds internal, including previews. A build, signature or checksum alone cannot authorize delivery. Continue subsequent work in parallel unless an explicit requirement or a real dependency needs the APK. Never wait for installation or feedback unless Archit reserved that step.

On the final ticket merge, pin the landed revision and use the repository's documented app module, debug variant, signing setup and private delivery location. Reuse a verified matching build or build in isolation. Give each file a unique ticket and commit name. Give the lead the verified file and checksum for delivery. Do not publish publicly, use release keys or commit binaries. If there is no installable target, report that explicitly.

For application work, publish the branch result and combined results separately in Testing. The lead runs the team-lead delivery proof gate at merge against fresh remote IDs, then landed after verifying the resulting commit. Stop a failed transition and route the gap. A clean Git merge alone is insufficient.
