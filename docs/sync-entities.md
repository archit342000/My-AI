# Sync entities

Wire objects of `docs/sync.md`: field names, JSON types, the server column and which fields are last-writer-wins (LWW: sent as `{v, at}` in a
push, resolved by `field_ts`, see `docs/sync.md` "Last-writer-wins"). Every pulled object also carries `entity`, `uuid` (settings: `key`), `rev` and
`deleted_at`. "server" means the field is never accepted from a device. A field absent in a push is left unchanged. Times are epoch milliseconds;
columns that store seconds (`timestamp`) are converted. Unknown fields MUST be ignored by clients.

Sync column: `LWW` last-writer-wins, `server` set by the server only, `imm` immutable after creation (the device sets it once, at creation).

### chat (table `chats`)

| Wire field | Type | Column | Sync |
|------------|------|--------|------|
| `uuid` | string | `uuid` | imm |
| `id` | string | `id` | server (REST id, see Ids) |
| `rev` | integer | `rev` | server |
| `deleted_at` | integer or null | `deleted_at` | server |
| `history_rev` | integer | `history_rev` | server |
| `forked_from` | string or null | `forked_from` | server |
| `fork_point` | string or null | `fork_point` | server |
| `updated_at` | integer | `timestamp` | server |
| `title` | string | `title` | LWW |
| `is_custom_title` | boolean | `is_custom_title` | LWW |
| `last_model` | string or null | `last_model` | LWW |
| `vision_model` | string or null | `vision_model` | LWW |
| `model_engine` | string: `my_ai` or `device`; absent means `my_ai` | `model_engine` | LWW |
| `max_tokens` | integer | `max_tokens` | LWW |
| `thinking_budget_tokens` | integer | `thinking_budget_tokens` | LWW |
| `enable_thinking` | boolean | `enable_thinking` | LWW |
| `temperature` | number | `temperature` | LWW |
| `top_p` | number | `top_p` | LWW |
| `top_k` | integer | `top_k` | LWW |
| `min_p` | number | `min_p` | LWW |
| `presence_penalty` | number | `presence_penalty` | LWW |
| `frequency_penalty` | number | `frequency_penalty` | LWW |

`model_engine` `device` names a model that exists only on a phone (Edge AI Core). The server never routes a turn on such a chat (a web turn asks the person to pick a server model) and another phone shows "model on another device". Chat settings not listed (modes, persona, workspace, research state, compression) stay server-side in v1. The server sets `model_engine` and `last_model` where it already knows them.

### message (table `messages`)

A message's content is immutable from a device. Messages are created by `messages[]` in a push block (fields below marked `imm`) or by the server.

| Wire field | Type | Column | Sync |
|------------|------|--------|------|
| `uuid` | string | `uuid` | imm |
| `chat_uuid` | string | `chat_id` (joined to `chats.uuid`) | imm |
| `ord` | integer | `id` | server (read-only) |
| `rev` | integer | `rev` | server |
| `deleted_at` | integer or null | `deleted_at` | server |
| `role` | `user`, `assistant`, `tool` | `role` | imm |
| `content` | string, at most 1 MiB | `content` | imm (server may edit in place) |
| `reasoning_content` | string or null | `reasoning_content` | imm |
| (none) | `anthropic_thinking` | - | server-only: stored signed thinking blocks, never on the wire |
| `model` | string or null | `model` | imm |
| `tool_calls` | list or null (OpenAI shape) | `tool_calls` | imm |
| `tool_call_id` | string or null | `tool_call_id` | imm |
| `name` | string or null | `name` | imm |
| `parent_uuid` | string or null (the user message that anchors the turn) | `parent_id` (mapped to a uuid) | server |
| `attachments` | list of `{sha256, name, size, mime_type}` | `attachments` (`file_id` is internal) | imm |
| `duration_ms` | integer or null | `duration_ms` | imm |
| `status` | `complete`, `incomplete`, `failed`; absent means `complete` | `status` | imm (server sets it where it knows: Stop, errors) |
| `created_at` | integer | `timestamp` | imm |

The web shows an `incomplete` or `failed` reply as such. A device edit is a tombstone plus a new message; a server edit bumps `rev` and clients overwrite by rev.

### skill (table `skills`)

Skill folder files (`SKILL.md` front matter beyond name and description, scripts, assets) are not synced: `instructions` carries the `SKILL.md` body, and a pushed bundle field is `rejected` (`invalid_request`); `docs/sync-content.md`.

| Wire field | Type | Column | Sync |
|------------|------|--------|------|
| `uuid` | string | `uuid` | imm |
| `name` | string, unique per user among live rows | `name` | LWW |
| `description` | string | `description` | LWW |
| `instructions` | string | `instructions` | LWW |
| `updated_at` | integer | `timestamp` | server |

### persona (table `personas`)

A pushed persona whose `name` clashes with another live persona of the user (ignoring case and surrounding spaces) is `ignored` with `name_conflict`, as for skills. More in `docs/sync-content.md`.

| Wire field | Type | Column | Sync |
|------------|------|--------|------|
| `uuid` | string | `uuid` | imm |
| `name` | string | `name` | LWW |
| `content` | string | `content` | LWW |
| `is_default` | boolean | `is_default` | LWW |
| `research_mode` | boolean | `research_mode` | LWW |
| `file_system_mode` | boolean | `file_system_mode` | LWW |
| `browsing_mode` | boolean | `browsing_mode` | LWW |
| `git_mode` | boolean | `git_mode` | LWW |
| `code_execution_mode` | boolean | `code_execution_mode` | LWW |
| `updated_at` | integer | `timestamp` | server |

### memory (table `memories`)

| Wire field | Type | Column | Sync |
|------------|------|--------|------|
| `uuid` | string | `uuid` | imm |
| `content` | string | `content` | LWW |
| `tag` | string | `tag` | LWW |
| `updated_at` | integer | `timestamp` | server |

### setting (table `user_settings`)

Identity is `key` (per user), no uuid. Pulled and pushed as an entity item keyed by `key`; a deleted key is revived by a later write (`docs/sync.md`, "rev and tombstones"). A key that names a credential (`password`, `token`, `api_key`, ...), or a `value` holding a credential-named object key, is refused and never pulled with its value: `docs/user-data.md`.

| Wire field | Type | Column | Sync |
|------------|------|--------|------|
| `key` | string | `key` | imm |
| `value` | any JSON | `value` | LWW |
| `rev` | integer | `rev` | server |
| `deleted_at` | integer or null | `deleted_at` | server |
| `updated_at` | integer | `updated_at` | server |

### mcp_server (table `mcp_servers`)

No environment or credential is synced: a definition holds only what is needed to name and reach the server. A push item with a credential field (`headers`, `env`, `api_key`, ...), a URL with user-info or a credential parameter, or a credential token in `command` or `args` is `rejected` (`invalid_request`); a stored value that breaks these rules is blanked on pull. A definition needs a `url` or a `command` (`docs/user-data.md`).

| Wire field | Type | Column | Sync |
|------------|------|--------|------|
| `uuid` | string | `uuid` | imm |
| `name` | string | `name` | LWW |
| `url` | string or null | `url` | LWW |
| `command` | string or null | `command` | LWW |
| `args` | list of strings | `args` (JSON) | LWW |
| `enabled` | boolean | `enabled` | LWW |
| `created_at` | integer | `created_at` | server |

### Example change

```json
{"entity": "skill", "uuid": "0193a1b2-c3da-7000-8111-22223333444a", "rev": 3, "deleted_at": null, "name": "Summarise", "description": "Short summaries", "instructions": "Be brief.", "updated_at": 1765000000000}
```
