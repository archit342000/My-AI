# Data and storage

All persistent state lives under `DATA_DIR` (`backend/config.py`, default `./backend/data`, `/app/backend/data` in Docker).
Mount it as a volume; losing it loses chats, files and vectors.

## Layout

| Path (under `DATA_DIR`) | Contents |
|------|----------|
| `chats.db` | SQLite database: all relational data (see below) |
| `chroma_db/` | ChromaDB persistent store: vector store for file RAG: the `file_store_vector` and `file_store_bm25` collections (`CHROMA_PATH`; no research or preference collections are written) |
| `files/` | Uploaded files (`FILE_STORAGE_PATH`) |
| `blobs/` | Sync attachment blobs, content-addressed per owner: `blobs/<user_id>/<sha256[0:2]>/<sha256>` (`BLOB_STORAGE_PATH`); `blobs/.tmp/` holds in-flight uploads and is safe to delete when the app is stopped. Blobs are not removed when a message or chat is deleted, and there is no quota yet |
| `file_systems/` | Physical storage for the virtual per-chat file system |
| `logs/` | `llm_calls/`, `tool_calls/`, `general/*.jsonl`, `app.log`, `network_index.jsonl` (see `docs/standards/errors-and-logging.md`) |
| `tasks/`, `cache/` | Background task state and cache files |

## SQLite

- Access only through `db` from `backend.database` (mixins in `backend/database/wrapper/`). Connections come from `make_connection`
  with a 30 s timeout and foreign keys on.
- Main tables: `users` (identity and role, seeded with the admin from `ADMIN_EMAIL`), `workspaces`, `chats`, `messages`, `sub_agent_messages`, `personas`, `skills`, `memories`, `files`, `collections`,
  `file_systems` (+ `file_system_versions`, `file_system_permissions`), `pending_callbacks`,
  `system_settings`, `clipboard`, `code_execution_history`, the provider tables `providers` and `provider_models`, `access_token_deletions` (see below), and the sync tables below. `backend/database/init_db.py` is the authority for columns.
- Ownership: `workspaces`, `chats`, `personas`, `skills` and `memories` carry `user_id` (nullable column, no foreign key); the sync tables (`devices`, `user_settings`, `mcp_servers`, `sync_changes`, `sync_pushes`, `attachment_blobs`) carry `user_id` directly; every other table
  inherits its owner through `chat_id` or `workspace_id` (artifact tables through `file_system_id`; `users`, `system_settings`, `providers`, `provider_models` and `access_token_deletions` are global). On every start `init_db()` assigns ownerless root rows to the admin and stops with an
  error when they exist and no admin is configured, or when ownerless skills share a name with another skill (rename or delete the duplicates). Skill names are unique per user among live rows (partial unique index `idx_skills_user_name_live` over `user_id IS NOT NULL AND deleted_at IS NULL`, so a tombstoned skill frees its name); triggers (`trg_skills_unowned_name`, `..._update`) also reject any skill write that would share a live name with another skill when either is ownerless (NULL owners are distinct in a unique index; the wrapper now always sets an owner, so they only guard legacy or direct writes).
- Artifact (`file_systems`) ids are UUID4 strings. Older artifacts may still have per-owner numeric ids, which keep working.
  `init_db()` drops the legacy `file_system_counters` table (migration 14). It held only per-owner sequence numbers, no user
  data; see Migrations rule 4 below.
- `chats.is_temporary` (integer, default 0) is 1 for a temporary chat nobody has saved: it is left out of the chat lists and removed after `TEMPORARY_CHAT_TTL_SECONDS` of inactivity, on its owner's next chat-list request; saving clears it.
- `messages.duration_ms` and `sub_agent_messages.duration_ms` are nullable integers (milliseconds): on a `tool` row the call's run time, on a turn's last assistant row the whole turn's time (`set_turn_duration`); `NULL` on rows written before the column existed (no backfill).
- `messages.anthropic_thinking` and `sub_agent_messages.anthropic_thinking` are nullable JSON lists of the signed thinking blocks an Anthropic model returned for that assistant message: opaque, server-only replay state (see "Signed thinking column and rollback" below); the chat read removes them.
- `messages.attachments` is a nullable JSON list of file references (`file_id`, `name`, `size`, `mime_type`, and `sha256` when the file was linked to a sync blob at send time, see `backend/files/blob_link.py`) kept on user messages
  so attachments survive a reload and Retry. It is an additive column; `init_db()` backfills it once from existing `files` collections.
- Sync (`docs/sync.md`): `chats`, `messages`, `skills`, `personas` and `memories` also carry `uuid` (unique UUIDv7, the sync identity; a chat whose `id` is already a UUIDv7 keeps it), `rev` (starts at 1),
  `deleted_at` (epoch ms tombstone) and, except `messages`, `field_ts` (JSON of per-field last-writer-wins times). `chats` adds `history_rev`, `forked_from`, `fork_point` and `model_engine`; `messages` adds `status`.
  `user_settings` and `mcp_servers` (per-user settings and MCP definitions, never credentials; one writer, `backend/database/sync_entity_tx.py`) are described in `docs/user-data.md`. A device push of a skill, persona or memory also writes through `sync_entity_tx.py` (a pushed row has `id` equal to its `uuid`); persona names stay route-checked on the web and the push check mirrors it (`docs/sync-content.md`).
  New tables: `sync_changes` (per-user change log: `seq`, `entity`, `ref`, `chat_uuid`, `rev`, `origin_device_id`, `changed_at`, random `nonce` for the cursor check), `sync_pushes` (replay log), `devices` (hashed tokens; `via` is `signin`, or `pairing` on rows created before email-only sign-in; added to an existing table by the same step with default `pairing`; `access_token_id` and `access_client_id` are the Cloudflare id and Client ID of the device's own Access service token, added by the same step and NULL on rows created before per-device tokens), `user_settings`, `mcp_servers`, `attachment_blobs`.
  Triggers `trg_<table>_sync_uuid` give rows written by older code a `uuid`. All are created by `_migrate_sync_schema` (step 17) and are empty or backfilled: one log row per live row, temporary chats left out.
- Tombstones: deleting a chat, message, skill, persona or memory sets `deleted_at` and bumps `rev` instead of removing the row (a deleted chat's messages are tombstoned with their content erased and its `title` blanked; server-internal child rows are still deleted). Every read filters `deleted_at IS NULL`, so a deleted chat id answers 404 and is never reused. Every write to a synced column writes its `sync_changes` row through `backend/database/sync_log.py` in the same transaction, which also does the `rev` bump except for a message edit and a turn duration (one SQL statement each).
- Providers (`providers`, `provider_models`, step 18): the admin-global registry of model providers (`kind` is `llamacpp`, `openai` or `anthropic`, checked by the wrapper; no `user_id`) and their models. They are server-only and never part of the sync contract (`docs/sync.md` has no provider entity). Provider keys: `providers.key_encrypted` holds only a `v1.` AES-256-GCM token made by `backend/providers/crypto.py` under the `PROVIDER_KEY_SECRET` Docker secret; reads return `has_key`, never the token or the key. Losing or changing the secret makes the stored keys unreadable and startup stops naming the providers. Back the secret up separately from `DATA_DIR`. With no secret and no stored key the app process starts normally, but Docker Compose still needs `secrets/PROVIDER_KEY_SECRET` to exist (create it before `compose up` on an upgrade); the secret must come from `openssl rand`, only its length is checked.
- The built-in `llamacpp` provider and its models are seeded once at first start from the proxy's model config (context windows from `model_metadata`, vision from the role map; chat models are assumed to support tools, thinking is off), guarded by the `llamacpp_seeded` system setting; after that nothing is re-added, so an admin's edits and deletions (even of the provider) persist. Resetting that setting re-seeds.
- One writer at a time. Keep transactions short and never hold one across `await` or network calls (`docs/pitfalls.md`).

## Migrations

There is no version table. `init_db()` runs on every start and must be idempotent:

1. Add new tables with `CREATE TABLE IF NOT EXISTS`.
2. Add columns by checking `PRAGMA table_info` and then `ALTER TABLE ... ADD COLUMN` with a default.
3. Renames and constraint changes recreate the table inside one transaction and also recreate child tables that reference it. Step 11 does this with `_rebuild_table_with_cascade` in `backend/database/init_db.py`: new table, copy by column name, drop, rename, re-create indexes, inside a per-table savepoint with foreign keys off (steps 0-10 are committed first, and `_assign_owners` commits before its skills rebuild, so each earlier step must stay idempotent), so a failed copy leaves the original table untouched. `_repair_leftover_old_tables` restores `<table>_old` leftovers from earlier failed runs on start, or logs them when both tables hold rows.
4. Backfill data in the same step. Never drop user data without an explicit, documented decision.
5. Add a test in `backend/database/tests/` that runs `init_db()` twice and against a database created by the previous schema.
   `backend/database/tests/legacy_fixture.py` builds a realistic previous-schema database (from `legacy_schema.py`); `test_sync_migration.py` copies it, migrates the copy and checks every old row and relation, a no-op rerun and the rollback.
   To copy-test a real database, make a copy with `sqlite3 chats.db ".backup <file>"` and run `MYAI_REAL_DB_COPY=<file> venv/bin/python -m pytest backend/database/tests/test_sync_migration.py`; it copies the file again and never opens the live one.

### Sync migration and rollback

Step 17 (`_migrate_sync_schema`) runs inside one `BEGIN IMMEDIATE` transaction after the owner backfill: add missing columns, create the tables, backfill `uuid` (UUIDv7 from the row's timestamp), indexes, triggers, seed `sync_changes`. A failure rolls it all back and stops startup. The backfill holds the write lock, so stop other writers (including `backend/auth/cli.py`) before the first start on a large database; the `skills` rebuild of step 16 is its own committed step. A rerun changes nothing.
`skills` is rebuilt once from `SKILLS_TABLE_SQL` (no table-level `UNIQUE`). Rollback never runs automatically. The primary rollback is restoring the pre-upgrade backup (see Backup and restore). To downgrade without a restore, stop the app and run these statements in order inside one transaction (`BEGIN;` before, `COMMIT;` after; SQLite DDL is transactional) with SQLite 3.35 or newer (`DROP COLUMN`; Docker has 3.40). Tombstoned skills are not copied back, and dropping `deleted_at` makes tombstoned chats, messages, personas and memories visible again to the old release, so restore the backup instead once any tombstone exists.

```sql
DROP TRIGGER IF EXISTS trg_chats_sync_uuid;
DROP TRIGGER IF EXISTS trg_messages_sync_uuid;
DROP TRIGGER IF EXISTS trg_skills_sync_uuid;
DROP TRIGGER IF EXISTS trg_personas_sync_uuid;
DROP TRIGGER IF EXISTS trg_memories_sync_uuid;
DROP TRIGGER IF EXISTS trg_skills_unowned_name;
DROP TRIGGER IF EXISTS trg_skills_unowned_name_update;
DROP INDEX IF EXISTS idx_chats_uuid;
DROP INDEX IF EXISTS idx_messages_uuid;
DROP INDEX IF EXISTS idx_skills_uuid;
DROP INDEX IF EXISTS idx_personas_uuid;
DROP INDEX IF EXISTS idx_memories_uuid;
DROP INDEX IF EXISTS idx_skills_user_name_live;
DROP INDEX IF EXISTS idx_sync_changes_user_seq;
DROP INDEX IF EXISTS idx_sync_changes_user_ref;
DROP INDEX IF EXISTS idx_devices_user_id;
DROP INDEX IF EXISTS idx_mcp_servers_uuid;
DROP INDEX IF EXISTS idx_mcp_servers_user_id;
DROP TABLE IF EXISTS sync_changes;
DROP TABLE IF EXISTS sync_pushes;
DROP TABLE IF EXISTS devices;
DROP TABLE IF EXISTS user_settings;
DROP TABLE IF EXISTS mcp_servers;
DROP TABLE IF EXISTS attachment_blobs;
ALTER TABLE chats DROP COLUMN model_engine;
ALTER TABLE chats DROP COLUMN fork_point;
ALTER TABLE chats DROP COLUMN forked_from;
ALTER TABLE chats DROP COLUMN history_rev;
ALTER TABLE chats DROP COLUMN field_ts;
ALTER TABLE chats DROP COLUMN deleted_at;
ALTER TABLE chats DROP COLUMN rev;
ALTER TABLE chats DROP COLUMN uuid;
ALTER TABLE messages DROP COLUMN status;
ALTER TABLE messages DROP COLUMN deleted_at;
ALTER TABLE messages DROP COLUMN rev;
ALTER TABLE messages DROP COLUMN uuid;
ALTER TABLE personas DROP COLUMN field_ts;
ALTER TABLE personas DROP COLUMN deleted_at;
ALTER TABLE personas DROP COLUMN rev;
ALTER TABLE personas DROP COLUMN uuid;
ALTER TABLE memories DROP COLUMN field_ts;
ALTER TABLE memories DROP COLUMN deleted_at;
ALTER TABLE memories DROP COLUMN rev;
ALTER TABLE memories DROP COLUMN uuid;
ALTER TABLE skills RENAME TO skills_sync;
CREATE TABLE skills (
    id TEXT PRIMARY KEY,
    name TEXT,
    description TEXT,
    instructions TEXT,
    timestamp REAL,
    user_id TEXT DEFAULT NULL,
    UNIQUE(user_id, name)
);
INSERT INTO skills (id, name, description, instructions, timestamp, user_id) SELECT id, name, description, instructions, timestamp, user_id FROM skills_sync WHERE deleted_at IS NULL;
DROP TABLE skills_sync;
CREATE INDEX idx_skills_user_id ON skills(user_id);
CREATE TRIGGER trg_skills_unowned_name BEFORE INSERT ON skills
WHEN NOT EXISTS (SELECT 1 FROM skills WHERE id = NEW.id) AND EXISTS (SELECT 1 FROM skills WHERE name = NEW.name AND id <> NEW.id AND (user_id IS NULL OR NEW.user_id IS NULL))
BEGIN SELECT RAISE(ABORT, 'UNIQUE constraint failed: skills.name'); END;
CREATE TRIGGER trg_skills_unowned_name_update BEFORE UPDATE OF name, user_id ON skills
WHEN EXISTS (SELECT 1 FROM skills WHERE name = NEW.name AND id <> NEW.id AND (user_id IS NULL OR NEW.user_id IS NULL))
BEGIN SELECT RAISE(ABORT, 'UNIQUE constraint failed: skills.name'); END;
```

### Provider migration and rollback

Step 18 (`_migrate_provider_schema`) creates `providers` and `provider_models` with `CREATE TABLE IF NOT EXISTS`; it touches no existing table. Rollback never runs automatically: stop the app and run these statements (rolling back deletes every provider and its stored key):

```sql
DROP TABLE IF EXISTS provider_models
DROP TABLE IF EXISTS providers
```

Recovery when `PROVIDER_KEY_SECRET` is lost (the app will not start): restore the secret, or back up `chats.db`, stop the app, run `sqlite3 DATA_DIR/chats.db "UPDATE providers SET key_encrypted = NULL"`, start it; the providers have no key (and are unusable) until the keys are entered again with `PUT /api/providers/<id>/key`. To change the secret, do the same after setting the new one.

### Access token deletions and rollback

Step 19 (`_migrate_access_token_deletions`) creates `access_token_deletions` with `CREATE TABLE IF NOT EXISTS`; it touches no existing table. One row per Cloudflare Access service token of a signed-out device that is not yet confirmed deleted: `token_id` (the token's Cloudflare id, not secret), `device_id`, `created_at`, `not_before` (epoch ms when it may next be claimed), `attempts` and `claimed_by` (the current owner's claim). `DeviceOpsMixin.revoke_device` adds the row in the same transaction as the revoke; `backend/auth/access_token_cleanup.py` claims a row with a lease (`not_before` moved past the lease), deletes the token and removes the row, or gives it back for the next try (`docs/cloudflare-access.md`, part 6). Server-only and global: never synced. Rollback never runs automatically: stop the app and run this statement (it forgets the pending deletions; delete their `my-ai-device-<device id>` tokens in Cloudflare by hand):

```sql
DROP TABLE IF EXISTS access_token_deletions
```

### Signed thinking column and rollback

`messages.anthropic_thinking` and `sub_agent_messages.anthropic_thinking` are nullable JSON lists of the signed `thinking` and `redacted_thinking` blocks an Anthropic model returned for that assistant message (one row per model call). They are opaque server state used to replay the open tool loop: never edited, never sent to the client (the stream does not carry them and the chat read removes them), and not part of the sync contract. `NULL` for every other row. The column comes from the `message_cols` and `sub_agent_cols` lists and both migration-11 rebuild templates. Rollback never runs automatically and is only needed to remove the column (an older release ignores it); it deletes the stored blocks. Stop the app and run these statements in one transaction (`BEGIN;` before, `COMMIT;` after; SQLite 3.35 or newer):

```sql
ALTER TABLE messages DROP COLUMN anthropic_thinking
ALTER TABLE sub_agent_messages DROP COLUMN anthropic_thinking
```

### Source chat column and rollback

`file_systems.source_chat_id` is a nullable chat id: the chat a workspace file was made from (set when a chat creates a file under `workspace/`; `NULL` for files made on the workspace page and for chat-owned files). The Workspace page reads it to show where a file came from; it is server-only and not part of the sync contract. The list route also returns each file's `file_size` in bytes, and `GET /api/chats` returns `message_count` (user and assistant messages) per chat. Rollback never runs automatically and is only needed to remove the column (an older release ignores it). Stop the app and run this statement in one transaction (`BEGIN;` before, `COMMIT;` after; SQLite 3.35 or newer):

```sql
ALTER TABLE file_systems DROP COLUMN source_chat_id
```

## Vector store

- ChromaDB collections are managed only by `RAGManager` (`backend/rag/manager.py`). If the embedding model changes dimension, the
  manager recreates the collection, so re-indexing is automatic but not free.
- Retrieval is hybrid (vector plus BM25). Tune parameters with the grid-search scripts in `scripts/`; see `backend/rag/README.md`.

## Backup and restore

- Back up by stopping the app (or at least pausing writes) and copying the whole `DATA_DIR`: database, `files/`, `blobs/` and `chroma_db/` belong together. Copying `chats.db` alone while the app
  runs can capture an inconsistent state; `sqlite3 chats.db ".backup <file>"` is a live copy of the database only (good for the migration test above, not a deploy backup).
- Restore by stopping the app, replacing `DATA_DIR`, and starting it; `init_db()` migrates older databases forward.
- A restore returns everything to backup time, including the sync state: `devices` (a device revoked after the backup works again, one signed in after it is gone), `attachment_blobs` with the blob files, and `sync_changes`.
  Note the device list before restoring; afterwards sign out again the devices that were signed out, and sign in again on the phones that are missing (`docs/cloudflare-access.md`).
- A phone whose device row survived the restore and that pulled past the backup point gets `409 cursor_invalid` on its next pull (its cursor names a log row the restored history does not have, or one with another `nonce`) and resyncs from the start in snapshot mode, dropping rows the restored history lacks and keeping its unpushed outbox (`docs/sync.md`). A phone signed in after the backup gets `401` until it signs in again.
- Tombstones and blobs are kept indefinitely (no purge or garbage collection in v1), so the database and `blobs/` only grow.
- Log files are safe to delete or rotate; everything else is user data.
