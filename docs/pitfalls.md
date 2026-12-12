# Known pitfalls

Add an entry when you find or fix a bug that could affect others, or when a fix reveals a deeper
workflow issue. Keep each entry to the core lesson.

## Inference and streaming

- **Missing `<think>` tags:** llama.cpp returns reasoning in `reasoning_content` without `<think>` tags. Do not assume
  they are in the stream; wrap reasoning explicitly before saving it to SQLite.
- **Empty `content` with schema-constrained output:** when `response_format` enforces a JSON schema, `content` can be
  `None` or `""` (first seen with LM Studio, the previous backend; recheck against llama.cpp). Do not loop waiting for it;
  read the JSON from `reasoning_content`.
- **Vision payloads in tool messages:** base64 image data bloats logs, history and context. Truncate it before logging
  (`backend/logging`) and keep it out of persisted tool messages; send images only in the turn that needs them.
- **Streams outlive requests:** a turn keeps running if the client disconnects. Stream state lives in `response_cache`
  (WAL-backed), and clients re-attach through `/api/chats/<chat_id>/stream`. Do not tie generation to the request lifetime.
- **State restoration on failures:** when a turn or tool call fails, restore the previous state instead of leaving
  partial messages or half-applied tool results behind.
- **A registry window decides compaction:** a chat on a provider model compacts at that model's `context_window`; a test
  fixture with a tiny window starts a summary call that eats a scripted fake reply. Give test models a realistic window.

## Editing

- **File truncation on edits:** full-file writes to large files (`app.py`, `backend/chat/router.py`) can silently drop code.
  Use targeted edits and check the diff.
- **Sandbox first** for complex logic: prove it in `scratch/` or a temporary container before wiring it into the app.

## Database

- **Database locked errors:** SQLite allows one writer. Keep transactions short, never hold one across an `await`
  or a network call, and use `BEGIN IMMEDIATE` for multi-statement writes. The connection timeout is 30 s.
- **Foreign-key delete order in `delete_chat` / `delete_all_chats`:** SQLite enforces `PRAGMA foreign_keys=ON` per
  statement. Delete child rows in `file_system_versions` and `file_system_permissions` before `file_systems`, and all
  server-internal chat-level children before the chat; the chat row and its messages are tombstoned, not deleted
  (`docs/data.md`, Tombstones). Otherwise you get `sqlite3.IntegrityError: FOREIGN KEY constraint failed`
  when a chat has file attachments. Wrap the whole sequence in one `BEGIN IMMEDIATE` transaction.
- **Table-recreate migrations:** renaming or recreating a parent table can leave child foreign keys pointing at the
  old name (`file_system_versions` once referenced a dropped `file_systems_old`). Recreate children in the same
  migration. See `backend/database/init_db.py`.

## Testing and tooling

- **Running tests without the right environment:** many modules (especially `backend/`) need `EMBEDDING_URL`,
  `AI_URL` and `PYTHONPATH=.` set to bypass validation. See `docs/standards/testing.md`.
- **MCP service tests need their own dependencies:** `code_runner_mcp` tests must run from inside that directory
  (`PYTHONPATH=.`); `playwright_mcp` tests need its pinned Starlette and fail under the main `venv`.
- **RAG grid search:** synthetic test data must be highly discriminative. Generic or repetitive data causes
  zero-recall metrics.

## Multi-user

- **No full current user outside the request:** `current_user()` is a context variable set by `authenticate_request`. The task
  worker runs the turn inside `user_context({"id": owner})` (task recovery logs under it too), so there is an id but no email or role; tools and
  streaming generators take the owner from the chat (`db.get_chat_owner`) and look the role up (`db.get_user`) rather than
  assuming the request's user.
- **A JWKS outage fails closed:** if Access's signing keys cannot be fetched and none are cached (they are cached for 300 s),
  every request is `401` and `auth_jwks_error` is logged until the next successful fetch.

## Docker and sandboxing

- **`RLIMIT_NPROC` is counted host-wide per uid.** Without a user namespace a container uid is the same uid as on the host, so a limit
  of 64 is already exceeded when a host user with that uid runs hundreds of processes; set the limit after the uid switch, and give
  sandbox users uids no host user has (the code runner uses 61001 and 61002).
- **Docker `tmpfs` mounts are `noexec` by default.** Compiled output cannot run from them; the code runner's `/tmp` is mounted `exec`
  (a Go build failed with a 64 MB `/tmp` in testing).
- **Compose ignores `uid`, `gid` and `mode` for file secrets.** A bind-mounted secret keeps the host file's owner and mode (a host
  user's uid can be a container user's uid). Mount it inside a root-only tmpfs directory to keep it from other uids.
- **Root without `CAP_DAC_OVERRIDE` cannot read or remove another uid's `0700` trees or SysV IPC objects.** Create and clean those as
  that uid (see `code_runner_mcp/runner_helper.py`), and create the directories the root server must read with explicit modes.

- **Docker cannot allowlist egress by host.** `internal: true` removes the route out and separate bridges isolate networks, but there is no per-destination policy. Give the sandbox egress only through a proxy with fixed upstreams (`pkg-proxy`), never by attaching the runtime to a non-internal network. In nginx, `proxy_set_header` is inherited only by locations that set none of their own: repeat the shared headers.

- **The sphere measures words once, where they stand.** The library's `OnSphere` measures its words when it mounts and measures again only when its own element changes size or text, or the fonts load; it does not notice words that move inside an element that keeps its size. So a block that moves (centred in an area that changes height, a header that slides with the panel) must be the whole area itself, and an entrance animation on it must not move (a fade, not a rise). Without this, dots show through the words until the next reload. `e2e/design-system.spec.ts` counts lit pixels inside every bare box and fails on this.
- **A `Sphere` must be mounted before the dead end that sets "open".** The strength hook reads `data-dim` once at render and then watches it from an effect; siblings' effects run in tree order. A `Sphere` placed after a `DeadEnd` misses the `open` and stays at reading strength. jsdom has no canvas: `src/test/setup.ts` gives every canvas a null context, so the sphere stays still in unit tests.
- **"Any Access Service Token" lets every service token of the account through Access.** A phone's device token is accepted only with its own service token because `authenticate_device` compares the JWT's `common_name` (the Client ID, exactly as Cloudflare returned it) with the Client ID stored for that device; do not loosen or skip that comparison, and do not store or compare the token's UUID instead (`docs/standards/security.md`, Authentication).

## Known defects (not yet fixed)

- `backend/tools/agents/research_agent/agent.py` uses undefined names (`MANAGE_TASK_LIST_TOOL`, `READ_FS_FILE_TOOL`,
  `REPLACE_FS_TEXT_TOOL`, `REPLACE_FS_LINES_TOOL`), and `research_utils.py` calls an undefined `_get_sampling_params`.
  Ruff reports them as `F821`; they are ignored in `pyproject.toml` until fixed. Remove the ignore with the fix.

- **Rocket Loader or auto-minify on the app's host breaks the sign-in page.** The `/device-signin` page runs one inline script pinned by a CSP hash; a rewritten script no longer matches and the page never signs in; the one inline style is hashed the same way, so a minified style loses the page's look. Turn both off for the host (`docs/cloudflare-access.md`, part 5).
