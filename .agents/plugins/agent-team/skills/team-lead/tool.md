# Running the team with Antigravity

## Models
Architect: Gemini Neon (High). Lead: Gemini Neon (Medium). Senior and junior: Gemini Helium (Medium). Scout, panel, validators, reviewers and implementation workers: Gemini Helium (Low). **Never Gemini Carbon** (for any role) or **Gemini Neon** (for senior or junior) unless Archit names it for this piece of work; say so in the brief. Always pass the model explicitly: a helper or session started without one inherits the caller's model or defaults to `flash`.

## Starting people
- Only the owning junior dispatches `implementation-worker` (Gemini Helium (Low)) for scoped implementation edits. Use the configured worker role with a fresh brief. No delivery session may be replaced by a subagent. If unavailable the junior does the work directly.
- `plan-validator` and `code-reviewer` are read-only Gemini Helium (Low) helpers for full-mode plan validation and mandatory application review. Confirm the configured mapping before dispatch. Keep host approval checks intact.
- For a required application review, use the temporary read-only `code-reviewer` subagent with the assigned lens and exact revision. It holds no ticket and cannot implement, approve or merge. Do not use it for routine agent-team maintenance. Respect host approvals.
- **Helpers** (scout, panel, validators, reviewers): use `invoke_subagent` with the role's name as `TypeName` (`scout`, `panel-architect`, `plan-validator`, `code-reviewer`) and `Model: "Gemini Helium (Low)"`. If a role is not pre-registered, define it from its `.md` file with `define_subagent` (read-only) and invoke it. Start those of one round in parallel in one turn, with fresh context.
- **Architect, senior and junior are always sessions of their own, never `invoke_subagent`,** however small the ticket is. Only the listed helpers and implementation workers are subagents. When no session can be started, say so; do not fall back to a subagent.
- **Separate sessions (`architect`, `senior`, `junior`):** start via Antigravity's local `ConversationService` (`CreateConversation` with `projectId`, `title`, `tags`, explicit `model`, and initial `prompt`; see the `conversations` skill). Reuse an idle session that already knows the ticket or repo when its model matches; its first step is to confirm its model and stop if wrong.
- **Look after five minutes** whether a session you started is really working: its `runState` via `GetConversation`, its model, and its branch.
- **A long brief goes on a branch** as a page (`brief/<ticket>`, `plans/...`). The first message is then short: fetch it, read all of it, do it to the end.
- Archit never has to start a session by hand. Never start, prompt or click Antigravity through a browser.
- If the session lacks the helper tool and no launch was denied, the lead starts them for it and passes their answers on unchanged.
- If a required independent check cannot run, say so and mark the ticket blocked. Never play the reviewer yourself and never change a model silently.

## Hearing back
Inspect host approval and input waits before counting a running session as working. Forward supported activeFlags with the real event cursor to the supervision ledger. On stale or unavailable events inspect the session and PR directly. Check the latest substantive result and running operation. If stalled, follow the lead recovery procedure immediately. Keep unrelated sessions moving.
Use `ConversationService` (`GetConversation` / `ListConversations`) and the pull request as the mailbox for hand-offs and questions. Before handing out branch work run `bash ~/.gemini/config/plugins/agent-team/skills/team-lead/watch.sh mark <checkout> <branch>`, afterwards run `watch.sh wait <checkout> <branch> <mark> 5` in the background (or use `schedule` timers — never shell `sleep`) so no turn ends with active work unwatched. After every wake, renew watches for all still-active assignments and cap each wait at the earliest remaining check-in deadline (10 minutes for every active session).

## Files
Laptop: Antigravity plugin at `~/.gemini/config/plugins/agent-team/` (`plugin.json`, `rules/AGENTS.md`, `skills/`, `agents/`). Repo: `.agents/plugins/agent-team/` (`plugin.json`, `skills/`, `agents/`) and `AGENTS.md` at the repo root.

Run the team-lead supervise.py watchdog alongside the tool’s session waits. Monitor its exit separately. A completed wait, status reply or worker exit requires reconciliation and renewed waits before continuing. Use the finish check on the full roster. A local watchdog alone cannot resume a closed chat.

Report meaningful progress at least every 10 minutes during active work, including long checks. Report results, blockers, approvals and handoffs immediately. Polling never resets the reporting deadline. Cap every wait at the earliest remaining deadline across all assignments. On timeout or tool error directly inspect all due sessions, act on blockers and restore waits. Use the actual report event time even if the message arrives late.
