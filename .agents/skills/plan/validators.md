# The validators

Two `plan_validator` helpers per round, fresh each time, together. Give each: the requirement and criteria, the plan's text (they have no Jira), a checkout at exactly the commit the plan is made against (they cannot run git: make a worktree for it, for pinned sibling repos too), their lens, and the answer form. From the second round also: which sections changed, and last round's valid blocking issues. Never your reasoning, nor the validation log.

**Lens 1: requirement and rules**
- Every part of the requirement and every criterion has a step, and a check that proves it. Nothing asked for is excluded; nothing unasked is planned.
- No step breaks a rule in the repo's docs. Quote the rule.
- The tests and docs the rules ask for are planned.
- Named files and symbols exist or are marked as new. The sections agree with each other; steps depend only on earlier ones; nothing is left to be filled in.
- The split into pieces is right: no file belongs to two pieces, every dependency between them is named, and none is claimed that does not exist.

Challenge unsupported feasibility claims. Can the named environment, permissions, fixture and observation method actually distinguish success from failure? Identify the specific missing evidence and affected steps. Reuse valid proof and do not demand final implementation at planning time.

Check for hidden contention in shared files and generated outputs. Verify the earliest useful integration can run with its named inputs, and that required browser, performance and final checks have observable outcomes. Flag invented dependencies or extra signoffs.

Reject criteria that depend on Archit testing, viewing captures or replying without an explicit instruction. Require a senior check with equivalent coverage. Preserve any genuine owner choice separately from the evidence.

**Lens 2: what goes wrong**
- Build it in your head exactly as written, then run it: the normal way, errors, timeouts, retries, a restart, empty or broken input, two at once.
- Look for a wrong order, races, things never released, state left after a failure, callers that see another behaviour, a neighbour that breaks.
- Would each check really fail if its step were done wrong?
- Describe each issue as a sequence: what happens, in which order, with which result, with the code.

A **generalist** covers both.

**The answer**
```text
VERDICT: PASS | FAIL
ISSUES:
1. [BLOCKING|MINOR] <section> - <what is wrong> - <evidence: file, line or quote> - <smallest correction>
CHECKED: <what was covered, and what could not be>
```
- BLOCKING: the plan cannot be carried out as written, or carrying it out breaks behaviour or a written rule. Everything else is MINOR.
- At most 7 issues per lens, 10 for a generalist, blocking first.
- From the second round check only what changed and the earlier blocking issues, unless the plan was redesigned.

**When one does not answer or ignores the form:** start it once more. If that fails too, judge on the other and write down which lens is missing. With none, the plan stays a draft.

Reject owner gates based solely on session reports or open labels. Require lead reconciliation with prior answers, delegation and the approved approach.
