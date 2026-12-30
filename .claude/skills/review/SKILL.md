---
name: review
description: Review a change with two fresh, independent reviewers, check every finding yourself, and report what is really wrong. Used by the junior in the review loop and for any review Archit asks for (diff, branch or pull request). Reports only, changes no code.
---

<!-- Built from the agent-team repo. Change it there, not here. -->

# Review

Required plan validation and application code review are authorized. `plan-validator` and `code-reviewer` are temporary read-only Haiku subagents. The separate-session rule applies to delivery roles. Include the configured role, model, scope and revision in each request. No routine user confirmation is needed. Temporary read-only code reviewers are subagents. The team lead, architect, senior and junior each use a separate session. Only scouts, panel members, validators and reviewers may be subagents. The instruction to avoid unnecessary reviews excludes duplicate checks and routine agent-team maintenance, including generated-only rollouts. It leaves mandatory application review intact. Review helpers report findings only. The senior approves and the lead merges.

## 1. What is reviewed
- The base, the head and all changed files, new ones included. Freeze the change while it is being reviewed: note the commit, or keep a copy of the diff.
- The requirement, the criteria and the plan's reviewer brief. Without a requirement say so.
- The repo's rules that apply, by path. Tests that failed before.
- The round: one more than the `### Round N` headings for this piece in the ticket's `## Review history` (or in the earlier reports). **Rounds 1 and 2: the whole change. From round 3: what the fixes changed, `Verification fix` entries included, who calls it, and what is still open.** When it is not known what changed since the last round, review everything.

Leave out plans, evidence and logs.

In delivery, review independent pieces concurrently as soon as each has a stable diff. Include the callers and any available integration evidence. Report a confirmed blocker immediately, then complete the round and bundle the findings. Separate blocking defects from minor findings and apply the existing resolution rules. Escalate the same failure twice in a row immediately. Track review and verification rounds per piece, senior and lead returns across the ticket. Reassignment never resets them.

## 2. Two reviewers, every round
Start two fresh `code-reviewer` helpers (Haiku) together, one lens each, with the brief in `reviewers.md`. However small the change is, reading it yourself does not replace them. For a very large change (over about 1,000 lines or 30 files) split each lens by files.

They only read files and cannot run commands: **save the diff to a file** outside the repo and give its path, or paste a small one.

They never get: the author's explanations, this conversation, earlier verdicts, your opinion.

A reviewer that started but failed or ignored the form is started once more. An approval denial is different. Stop the denied action, preserve the exact reason and notify the lead. A skill change does not authorize a retry or replace the missing review. Then say which lens is missing: that round is not complete.

## 3. Check every finding
Open the file and line. Throw out what is wrong, invented or a guess, and merge what is the same. Dismiss a finding that repeats one an earlier round rejected, put off or marked as older, and name that round, unless the code there changed since. This check is yours: the reviewers do not know earlier rounds. Mark problems that were there before and are not made worse: they are follow-ups, not part of this change.

Show it by running, when that is cheap and isolated: **confirmed**, **disproved** (drop it, with the evidence), **not reproduced** (keep it, say what you tried), or **static** when there is nothing to run.

Look yourself at the riskiest places: writing data, sign-in, deleting, calls to the outside.

## 4. Report
Round, what was covered at which commit, then the findings, worst first, each with an id (`R2-3`), file and line, the case that triggers it, what it does, evidence, state and a suggestion. Then the ones dismissed with a reason, the older problems, and what could not be judged. When nothing is wrong, say so plainly.

In a ticket the round is a `## Review history` comment with `### Round N - <date>`, the commit, and each finding as `R<N>-<k> [severity] file:line - problem - confirmed | not reproduced | static - Open`.

| Severity | Means |
|---|---|
| Blocker | breaks behaviour, loses data, a security hole, or the build fails |
| Major | a real fault or gap with limited reach; a written rule broken |
| Minor | works, but fragile, unclear or against the conventions |
| Nit | taste |

A review on its own ends here. In delivery the junior goes on with `resolve-review`, and new changes get a new round, five at most.
