# backend/database/wrapper
**Role:** specialized mixins that extend the `DatabaseWrapper` with domain-specific database operations.

## 📂 Subdirectories
| Folder | Responsibility |
| :--- | :--- |
| `tests/` | Unit tests for all mixins. |

## 📄 Core Files
| File | Purpose | Key Symbols |
| :--- | :--- | :--- |
| `artifact_ops.py` | Operations for artifacts (canvas-like objects); `flush_sse_chunks` also stores a turn's `anthropic_thinking` blocks (signed Anthropic thinking, opaque) on the assistant row. | `ArtifactOpsMixin` |
| `base.py` | Base functionality, logging, and connection helpers. | `BaseMixin` |
| `callback_ops.py` | Persistence for pending clarification callbacks; `get_callback_chat_id` finds the chat a callback belongs to. | `CallbackOpsMixin` |
| `chat_ops.py` | CRUD for chats, workspaces, and chat metadata; FK-safe delete ordering. Owner-scoped: list, create, name-check and `delete_all_chats` take a `user_id` (empty raises `ValueError`); `ensure_chat_exists(chat_id, user_id)` returns the stored owner; `get_chat_owner`, `get_workspace_owner` read the DB directly; `get_live_chat_id_by_uuid(user_id, uuid)` maps a sync uuid to the REST `id` of the user's live chat (the original of a fork); `get_all_chat_ids` is for system cleanup only. `get_listed_chats` returns the user's chats with content (message, file or chat artifact) and each one's `message_count` for the sidebar and workspace lists, without unsaved temporary chats (`is_temporary`); `get_expired_temporary_chats` finds the old ones. | `ChatOpsMixin` |
| `clipboard_ops.py` | Operations for chat clipboards. | `ClipboardOpsMixin` |
| `file_system_ops.py` | Operations for file system artifacts and versions. | `FileSystemOpsMixin` |
| `history_ops.py` | Logic for weaving message history and turn anchoring. | `HistoryOpsMixin` |
| `message_ops.py` | CRUD for messages and sub-agent messages. Main messages get a UUIDv7 (or the client's, `DuplicateMessageUuid` on a repeat) and a change-log row; edit, delete, Stop (`rollback_to_last_user_message`), regenerate and `clear_messages` tombstone instead of deleting; `get_messages` and `get_all_sub_agent_messages` parse `anthropic_thinking` as JSON when set (a value that is not JSON is returned as stored and the engine rejects it). | `MessageOpsMixin` |
| `persona_ops.py` | CRUD operations for AI system Personas. Per user: every method takes a `user_id` (empty raises `ValueError`), a foreign id is "not found", and the default persona is per user; `update_persona` keeps the stored `git_mode` and `code_execution_mode` when the caller passes none. | `PersonaOperations` |
| `preference_ops.py` | Operations for user preferences and profile memories. Per user (`user_id` required; foreign ids are "not found"; `clear_preferences` clears only the caller's). | `PreferenceOpsMixin` |
| `provider_ops.py` | Admin-global model providers and their models (`providers`, `provider_models`). Stores only the `v1.` key token (plaintext is rejected); returned dicts carry `has_key`, never the token. `get_provider_key_token` and `get_provider_key_tokens` are internal, for `backend/providers/crypto.py`. Input is validated here (`ValueError` with fixed messages). | `ProviderOpsMixin`, `PROVIDER_KINDS`, `apply_provider_model_refresh` (one transaction: insert new models without overwriting, fill null windows only) |
| `settings_ops.py` | Dynamic system preferences and allowlist configurations. | `SettingsOpsMixin` |
| `skill_ops.py` | Retrieval and execution details for custom assistant skills. Per user: `add_skill` is an upsert that cannot take over another user's id (returns False), names are unique per user. | `SkillOpsMixin` |
| `user_settings_ops.py` | A user's settings (`user_settings`): `get_user_settings` (stored JSON text), `set_user_setting` (revives a deleted key; cap `USER_SETTINGS_MAX`), `delete_user_setting`. Validated by `backend/user_data`, written by `sync_entity_tx`; reads return unsanitised text, only `user_data.public` parses it. | `UserSettingsOpsMixin` |
| `mcp_server_ops.py` | A user's MCP server definitions (`mcp_servers`): list, get, create (server UUIDv7, cap `USER_MCP_SERVERS_MAX`), update (merged row validated), delete. Same rules as above; `args` stays JSON text. | `McpServerOpsMixin` |
| `sync_ops.py` | The read behind sync pull: one snapshot of a user's change-log page (newest row per entity and ref, live temporary chats left out) and the current rows it names, tombstones included. Every statement that reads rows filters the caller's `user_id` (the cursor check reads only `seq` and `nonce`); `CursorInvalid` for a cursor from another history. | `SyncOpsMixin`, `CursorInvalid` |
| `sync_push_ops.py` | Entry points of sync push: `begin_sync_push` (the `PushTransaction`), `get_stored_push` (replay fast path, no write lock) and `lookup_sync_chat` (ownership probe for delete blocks; another user's chat reports only existence). | `SyncPushOpsMixin` |
| `task_ops.py` | Persistence related to background tasks. | `TaskOpsMixin` |
| `user_ops.py` | Users table: lookup by email or id, create, activate/deactivate, list. | `UserOpsMixin` |
| `device_ops.py` | Devices table (signed-in phones): create with token hash and how it was added (`via`: `signin`; `pairing` only on rows from before email-only sign-in), read with its user (and the Client ID of its own Access service token), list, revoke (which records the device's Access token id in `access_token_deletions` in the same transaction), throttled last-seen touch, and the pending deletions: claim with a lease (one owner at a time), finish, release, count. The device token is stored only as its hash; the service token's Cloudflare id and Client ID are stored as they are (neither is secret). | `DeviceOpsMixin` |
| `blob_ops.py` | Attachment blobs table (content-addressed bytes per owner): idempotent insert that reports whether a row was added, owner-scoped lookup. | `BlobOpsMixin` |

## 🧩 Architectural Context
*   **Composition:** These files are not intended to be used in isolation. They are inherited by `DatabaseWrapper` in `backend/database/db_wrapper.py` to form a unified interface.
*   **Inheritance Hierarchy:** Most mixins inherit from `BaseMixin` to gain access to common utilities and logging.
*   **FK Delete Order:** `delete_chat` and `delete_all_chats` manually delete the server-internal child rows (deepest FK first: `file_system_versions` → `file_system_permissions` → `file_systems` → other chat-level children) inside a single `BEGIN IMMEDIATE` transaction to avoid `sqlite3.IntegrityError: FOREIGN KEY constraint failed` when deleting chats with file attachments. The chat row and its messages are not removed but tombstoned (`deleted_at`; message content erased, chat `title` blanked); a tombstoned chat is invisible to every read, takes no write (`add_message` raises `ValueError`, `ensure_chat_exists` returns None) and its id is never reused. Skills, personas and memories are tombstoned the same way; `sync_log.py` in the parent folder does the `rev` bump and change-log row.

## 🛠️ Usage & Conventions
*   **Naming:** Methods follow a consistent naming convention (e.g., `get_chat`, `add_message`, `delete_workspace`).
*   **Encapsulation:** All SQL queries are encapsulated within these mixins to prevent leakages into the higher-level logic.
*   **Testing:**
    - **Local:** Unit tests in `tests/` verify SQL execution using an isolated temporary database.
    - **Run Command:** `EMBEDDING_URL="http://mock" AI_URL="http://mock" ./venv/bin/python3 -m pytest backend/database/wrapper/tests/`
    - `tests/conftest.py` documents the env var requirement; `tests/test_chat_ops.py` includes FK-safety regression tests for `delete_chat` and `delete_all_chats`, and tests for `get_listed_chats`.
