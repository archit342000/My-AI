# AGENTS.md

Guide for AI agents working on `My-AI`. Details live in `docs/`; this file only holds the rules that always apply.

## Always

1. **Read the local `README.md`** of a component before changing its code, and keep it accurate.
   If code and README disagree, trust the code and fix the README in the same change.
2. **Run the tests** for what you changed and the parent test directories, then `scripts/check.sh`, before calling a task done.
   Every source file needs a matching `tests/test_<module>.py`. See `docs/standards/testing.md`.
3. **Use `venv/bin/python`** for all Python. Never the system interpreter. Run `ruff check .` before finishing.
4. **Put configuration in `backend/config.py`**, use `db` from `backend.database` (no raw SQL), and log with `log_event()`.
5. **Do not mask errors** with fallbacks or empty `try/except`. Make small, incremental edits.
6. **Inference is external.** Never add logic to start, manage, or deploy the llama.cpp server here.
7. **Stop and ask** before doing anything that contradicts a documented rule.

## Where to look

| Need | Read |
|------|------|
| System overview, boundaries, component map | `docs/architecture.md` |
| Coding rules | `docs/standards/coding.md` |
| Python rules | `docs/standards/python.md` |
| TypeScript and React rules | `docs/standards/frontend.md` |
| The settings page, its phone layout, lists and leave guard | `docs/settings.md` |
| Docker and compose rules | `docs/standards/docker.md` |
| Security rules | `docs/standards/security.md` |
| API, SSE and WebSocket contracts | `docs/standards/api.md` |
| Errors and logging | `docs/standards/errors-and-logging.md` |
| Dependencies | `docs/standards/dependencies.md` |
| Review checklist, definition of done | `docs/standards/review.md` |
| Data layout, migrations, backups | `docs/data.md` |
| Phone sync contract (pull, push, fork, sign-in) | `docs/sync.md` |
| Per-user settings and MCP server definitions | `docs/user-data.md` |
| Skills, personas and memories in sync | `docs/sync-content.md` |
| Adding tools and MCP services | `docs/tools.md` |
| Releasing | `docs/release.md` |
| Cloudflare Access service token for phones | `docs/cloudflare-access.md` |
| Checklist for a sync or schema release | `docs/deploy-sync.md` |
| Testing rules and commands | `docs/standards/testing.md` |
| Commits, version, changelog | `docs/standards/git.md` |
| Branching model, merge gate | `docs/standards/gitflow.md` |
| Writing and maintaining docs | `docs/standards/docs.md` |
| Known traps | `docs/pitfalls.md` |
