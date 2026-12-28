# Running the team with Claude

## Models
Lead, architect and senior: Opus. Junior: Sonnet. Scout, panel, validators, reviewers: Haiku. **Never Fable** unless Archit names it for this piece of work. Always pass the model: a helper or session started without one takes the model of whoever started it.

## Starting people
- **Helpers** (scout, panel, validators, reviewers): the Agent tool with the role's name as `subagent_type` (`scout`, `panel-architect`, `plan-validator`, `code-reviewer`). If the role is not offered, use `Explore` with `model: "haiku"` and paste the role's text. Start those of one round in one message, so that they run together.
- **Senior on the laptop:** a session of its own when it owns a chain or will run for long, else an agent with the role `senior-dev`. Continue the same one with `SendMessage`; a new Agent call starts from nothing.
- **Architect and junior in the cloud:** `start_session` with `target: "cloud"`, the role's model, and a brief that stands alone. A cloud session starts from a clone: it has what is pushed, the skills in the repo's `.claude/`, and nothing from the laptop. Push the base branch first. Archit's standing request for cloud work covers these sessions; it does not cover other targets.
- If a cloud session cannot be started, say so and ask Archit to start it. Never start, prompt or click Claude through a browser.
- If an agent cannot start helpers itself, the lead starts them for it and passes their answers on unchanged.

## Hearing back
A cloud session may not be able to write to a laptop session. The pull request is the mailbox: the junior puts its hand-off there (`ship`), and opens a draft pull request with the question when it is stuck. The lead or senior reads it; answers go by `SendMessage` to the session's name, or as a comment on the pull request when that fails. Look every 5 minutes while work is running, silently when nothing changed.

## Files
Skills: `~/.claude/skills` on the laptop, `.claude/skills` in a repo. Roles: `agents/` beside them.
