# Running the team with Claude

## Models
Architect: Opus. Lead, senior and junior: Sonnet. Scout, panel, validators, reviewers: Haiku. Opus for a lead or senior only when Archit names it for this piece of work; say so in the brief. **Never Fable** unless Archit names it for this piece of work. Always pass the model: a helper or session started without one takes the model of whoever started it.

## Starting people
- Only the owning junior dispatches `implementation-worker` (Haiku) for scoped implementation edits. Use the configured worker role with a fresh brief. No delivery session may be replaced by a subagent. If unavailable the junior does the work directly.
- `plan-validator` and `code-reviewer` are read-only Haiku helpers for full-mode plan validation and mandatory application review. Confirm the configured mapping before dispatch. Keep host approval checks intact.
- For a required application review, use the temporary read-only `code-reviewer` subagent with the assigned lens and exact revision. It holds no ticket and cannot implement, approve or merge. Do not use it for routine agent-team maintenance. Respect host approvals.
- **Helpers** (scout, panel, validators, reviewers): the Agent tool with the role's name as `subagent_type` (`scout`, `panel-architect`, `plan-validator`, `code-reviewer`). If the role is not offered, use `Explore` with `model: "haiku"` and paste the role's text. Start those of one round in one message, so that they run together.
- **Architect, senior and junior are always sessions of their own, never the Agent tool,** however small the ticket is. Only the listed helpers and implementation workers are subagents. When no session can be started, say so; do not fall back to a subagent.
- **Senior on the laptop:** `start_session` with the role's model. Continue the same one with `SendMessage`.
- **Architect and junior in the cloud:** `start_session` with `target: "cloud"`, the role's model, and a brief that stands alone. A cloud session starts from a clone: it has what is pushed, the skills in the repo's `.claude/`, and nothing from the laptop. Push the base branch first. Archit's standing request for cloud work covers these sessions; it does not cover other targets.
- **The dispatcher.** The laptop cannot start a cloud session while Archit works from their phone. For that case one cloud session starts the others (Archit, 2026-12-28; tried the same day). `local.md` names it. Send it, with `SendMessage`: repository, environment, model by name, title, branch, the first message word for word, and "start exactly one". It uses `create_session` of the `claude-code-remote` server and reads back which model the new session got. It decides nothing, and starts only work Archit asked for. When it is refused or has to ask for approval, it stops and says so: no other way around.
- A cloud lead starts cloud sessions itself with the same tool.
- **Reuse before starting:** an idle session that already knows the ticket or the repo is asked first. Its first step is to say which model it runs on, and it stops when that is the wrong one.
- **Look after five minutes** whether a session you started or asked is really working: its state, its model, its branch. Old idle cloud sessions often run on another model than the job needs; then have the dispatcher start a new one at once.
- **A long brief goes on a branch** as a page (`brief/<ticket>`, `plans/...`). The first message is then short: fetch it, read all of it, do it to the end.
- The first message to every cloud session ends with: push early, and put your result in the pull request; send it to the session that started you as well.
- Archit never has to start a session by hand. Only when dispatcher and reuse both fail, say so in one sentence. Never start, prompt or click Claude through a browser.
- **Check machines** (`machines.md`): cloud sessions started like a junior (`start_session` with `target: "cloud"`, or the dispatcher with "start exactly N"), model Sonnet, title `Checks A`, `Checks B` ... Orders go by `SendMessage` to the title, results come as a comment on the pull request. They show as idle while a command runs in the background: their line on the pull request tells, not the list.
- If the session lacks the helper tool and no launch was denied, the lead starts them for it and passes their answers on unchanged.

## Hearing back
Inspect host approval and input waits before counting a running session as working. Forward supported activeFlags with the real event cursor to the supervision ledger. On stale or unavailable events inspect the session and PR directly. Check the latest substantive result and running operation. If stalled, follow the lead recovery procedure immediately. Keep unrelated sessions moving.
A cloud session cannot write to a laptop session, unless Archit allowed it on their device; do not ask for that. Cloud sessions can write to each other. The pull request is the mailbox: the junior puts its hand-off there (`ship`), and opens a draft pull request with the question when it is stuck. The lead or senior reads it; answers go by `SendMessage` to the session's name, or as a comment on the pull request when that fails.

**The lead runs `prs.py wait` over all open pull requests** (`supervision.md`) with `run_in_background`; its end wakes you. Start it again in the same turn, before you act on what it says. The steps below are for a single branch.

**Nothing wakes you by itself.** When your turn ends, a finished cloud session stays unnoticed until Archit writes. So no turn ends with work handed out and no watch running:
1. Before the message goes out: `bash ~/.claude/skills/team-lead/watch.sh mark <checkout> <branch>`.
2. After it: `bash ~/.claude/skills/team-lead/watch.sh wait <checkout> <branch> <mark> 5` with `run_in_background`. Its end wakes you. One watch for each branch; in a cloud session the path is `.claude/skills/team-lead/watch.sh`.
3. `CHANGED`: read the branch and the pull request. A hand-over: act on it at once. After every wake, immediately renew the watch for every still-active assignment with its latest mark, even on progress alone. Limit each wait to the time remaining until the next check-in (10 minutes for every active session). Keep the other watches live. After an interruption check all pending handoffs and re-arm missing watches.
4. `QUIET` or `BLIND`: see with `ListAgents` whether the session runs. Running: watch again. Idle with nothing handed in: ask it once, then use the dispatcher.

For a session on this laptop use `SendMessage` with `notify_when_idle: true` instead. The junior or architect ends its work with a comment on the pull request in the form of `handbook.md`; say so in the brief.

## Files
Skills: `~/.claude/skills` on the laptop, `.claude/skills` in a repo. Roles: `agents/` beside them.

Run the team-lead supervise.py watchdog alongside the tool’s session waits. Monitor its exit separately. A completed wait, status reply or worker exit requires reconciliation and renewed waits before continuing. Use the finish check on the full roster. A local watchdog alone cannot resume a closed chat.

Report meaningful progress at least every 10 minutes during active work, including long checks. Report results, blockers, approvals and handoffs immediately. Polling never resets the reporting deadline. Cap every wait at the earliest remaining deadline across all assignments. On timeout or tool error directly inspect all due sessions, act on blockers and restore waits. Use the actual report event time even if the message arrives late.
