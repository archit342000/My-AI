# Running the team with Codex

## Models
Lead and architect: Astra. Senior: Sol. Junior: Terra. Scout, panel, validators, reviewers: Luna. Use another model only when Archit names it.

## Starting people
- Only the owning junior dispatches `implementation_worker` (Luna) for scoped implementation edits. Use the configured worker role with a fresh brief. No delivery session may be replaced by a subagent. If unavailable the junior does the work directly.
- `plan_validator` and `code_reviewer` are read-only Luna (gpt-6-luna) helpers for full-mode plan validation and mandatory application review. Confirm the configured mapping before dispatch. Keep host approval checks intact.
- Roles are in `~/.codex/agents/<role>.toml`, in a repo in `.codex/agents/`. Tool names use underscores (`plan_validator`). Where only a general spawn exists, read the role's file and pass its instructions, model and effort yourself, with fresh context (`fork_turns none`).
- For a required application review, use the temporary read-only `code_reviewer` subagent with the assigned lens and exact revision. It holds no ticket and cannot implement, approve or merge. Do not use it for routine agent-team maintenance. Respect host approvals.
- **Helpers** (scout, panel, validators, reviewers) are temporary subagents, never sessions. They do not get the author's chat.
- **Architect, senior and junior are always sessions of their own, never subagents,** however small the ticket is. When no session can be started, say so; do not fall back to a subagent.
- **Senior on the laptop:** one session of its own, kept. Continue it with a follow-up message.
- **Architect and junior in the cloud:** Codex Cloud, in the repo's environment. The cloud runtime may have no Jira: give it the requirement and the approved brief or validated full plan in the brief, and write to Jira for it.
- **Check machines** (`machines.md`): Codex Cloud in the repo's environment, model Terra, titled `Checks A`, `Checks B` ... Where a cloud task cannot be kept open, each order is a task of its own with the whole first message in it. Results come as a comment on the pull request.
- If the session lacks the helper tool and no launch was denied, the lead starts them for it and passes their answers on unchanged.
- If a required independent check cannot run, say so and mark the ticket blocked. Never play the reviewer yourself and never change a model silently.

## Hearing back
Inspect host approval and input waits before counting a running session as working. Forward supported activeFlags with the real event cursor to the supervision ledger. On stale or unavailable events inspect the session and PR directly. Check the latest substantive result and running operation. If stalled, follow the lead recovery procedure immediately. Keep unrelated sessions moving.
**The lead runs `prs.py wait` over all open pull requests** (`supervision.md`) beside the session waits. Where the end of a background command does not wake you, run it in the turn and keep the turn open.
Use direct session messages where available. Wait on all active threads together with a cursor per thread and a timeout no later than the next required check-in. Read changed results, handle completed sessions, and resume unfinished assignments in their original sessions. Re-arm after every wake, including user interruptions. If no reliable wake is available keep the turn open and poll the sessions and PRs. The pull request is the mailbox for cloud work: the hand-off, and a draft pull request with the question when the junior is stuck. Before handing work to the cloud run `bash ~/.agents/skills/team-lead/watch.sh mark <checkout> <branch>`, afterwards `watch.sh wait` with that mark. Where the end of a background command does not wake you, keep the turn open until it ends.

## The five-hour limit
Before starting a stage, consider whether the plan's limit will hold for it. When the limit is close, stop at a clean point and release the ticket (`ticket`, `ownership.md`), so that another tool can go on.

## Files
Skills: `~/.agents/skills` on the laptop, `.agents/skills` in a repo.

Run the team-lead supervise.py watchdog alongside the tool’s session waits. Monitor its exit separately. A completed wait, status reply or worker exit requires reconciliation and renewed waits before continuing. Use the finish check on the full roster. A local watchdog alone cannot resume a closed chat.

Report meaningful progress at least every 10 minutes during active work, including long checks. Report results, blockers, approvals and handoffs immediately. Polling never resets the reporting deadline. Cap every wait at the earliest remaining deadline across all assignments. On timeout or tool error directly inspect all due sessions, act on blockers and restore waits. Use the actual report event time even if the message arrives late.
