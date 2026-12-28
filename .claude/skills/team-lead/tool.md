# Running the team with Claude

## Models
Lead, architect and senior: Opus. Junior: Sonnet. Scout, panel, validators, reviewers: Haiku. **Never Fable** unless Archit names it for this piece of work. Always pass the model: a helper or session started without one takes the model of whoever started it.

## Starting people
- **Helpers** (scout, panel, validators, reviewers): the Agent tool with the role's name as `subagent_type` (`scout`, `panel-architect`, `plan-validator`, `code-reviewer`). If the role is not offered, use `Explore` with `model: "haiku"` and paste the role's text. Start those of one round in one message, so that they run together.
- **Senior on the laptop:** a session of its own when it owns a chain or will run for long, else an agent with the role `senior-dev`. Continue the same one with `SendMessage`; a new Agent call starts from nothing.
- **Architect and junior in the cloud:** `start_session` with `target: "cloud"`, the role's model, and a brief that stands alone. A cloud session starts from a clone: it has what is pushed, the skills in the repo's `.claude/`, and nothing from the laptop. Push the base branch first. Archit's standing request for cloud work covers these sessions; it does not cover other targets.
- **The dispatcher.** The laptop cannot start a cloud session while Archit works from their phone. For that case one cloud session starts the others (Archit, 2026-12-28; tried the same day). `local.md` names it. Send it, with `SendMessage`: repository, environment, model by name, title, branch, the first message word for word, and "start exactly one". It uses `create_session` of the `claude-code-remote` server and reads back which model the new session got. It decides nothing, and starts only work Archit asked for. When it is refused or has to ask for approval, it stops and says so: no other way around.
- A cloud lead starts cloud sessions itself with the same tool.
- **Reuse before starting:** an idle session that already knows the ticket or the repo is asked first. Its first step is to say which model it runs on, and it stops when that is the wrong one.
- **Look after five minutes** whether a session you started or asked is really working: its state, its model, its branch. Old idle cloud sessions often run on another model than the job needs; then have the dispatcher start a new one at once.
- **A long brief goes on a branch** as a page (`brief/<ticket>`, `plans/...`). The first message is then short: fetch it, read all of it, do it to the end.
- The first message to every cloud session ends with: push early, and put your result in the pull request; send it to the session that started you as well.
- Archit never has to start a session by hand. Only when dispatcher and reuse both fail, say so in one sentence. Never start, prompt or click Claude through a browser.
- If an agent cannot start helpers itself, the lead starts them for it and passes their answers on unchanged.

## Hearing back
A cloud session cannot write to a laptop session, unless Archit allowed it on their device; do not ask for that. Cloud sessions can write to each other. The pull request is the mailbox: the junior puts its hand-off there (`ship`), and opens a draft pull request with the question when it is stuck. The lead or senior reads it; answers go by `SendMessage` to the session's name, or as a comment on the pull request when that fails. Look every 5 minutes while work is running, silently when nothing changed.

## Files
Skills: `~/.claude/skills` on the laptop, `.claude/skills` in a repo. Roles: `agents/` beside them.
