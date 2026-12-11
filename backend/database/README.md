# backend/database
**Role:** Provides a unified, modular persistence layer and a hybrid caching system for chat data, messages, workspaces, and application state.

## 📂 Subdirectories
| Folder | Responsibility |
| :--- | :--- |
| `wrapper/` | Domain-specific database operation mixins (chats, messages, artifacts, etc.). |

## 📄 Core Files
| File | Purpose | Key Symbols/Exports |
| :--- | :--- | :--- |
| `__init__.py` | Package entry point and singleton export aggregator. | `db`, `response_cache`, `init_db` |
| `cache_layer.py` | Hybrid row-level locking cache with Cache-Aside pattern. | `RowState`, `_log_cache_op` |
| `cache_system.py` | Response cache for active chat streaming with WAL support. | `ResponseCache`, `response_cache` |
| `db_layer.py` | Low-level SQLite connection management. | `make_connection`, `DB_PATH` |
| `db_wrapper.py` | Unified modular database wrapper using mixin composition. | `DatabaseWrapper` |
| `init_db.py` | Schema initialization, table creation, and data migrations. | `init_db`, `_assign_owners`, `_create_indexes` (the only place indexes are defined; re-run after table rebuilds) |
| `sync_log.py` | Bumps `rev` / `history_rev` for field writes and tombstones, stamps `field_ts` and writes `sync_changes` (message edit and duration bump their own row with one SQL statement, then log it here), inside the write's own transaction (no commit of its own). | `snapshot`, `finish`, `tombstone`, `tombstone_messages`, `bump_history`, `log_messages`, `DuplicateMessageUuid` |
| `sync_entity_tx.py` | The one writer of `rev`, `field_ts`, `deleted_at` and the `sync_changes` row of per-user settings, MCP definitions, skills, personas and memories (one `EntityTable` per entity, with options for the tables that existed before sync: TEXT `id` from the uuid, seconds `timestamp`, unique names, an exclusive default flag; cursor level, no commit, the caller owns the transaction; `transaction()` for web writes, `write_guarded` for one push item). Used by the web mixins and the push appliers; the LWW comparison stays in the caller (`backend/sync/lww.py`), so this layer imports nothing from `backend.sync`. | `EntityTable`, `TABLES`, `read_row`, `write_fields`, `write_guarded`, `name_taken`, `tombstone`, `transaction` |
| `sync_push_tx.py` | `PushTransaction`: the one `BEGIN IMMEDIATE` transaction of a sync push (state reads, append, tombstone, fork, last-writer-wins metadata, replay rows) and all its SQL; invalidates the caches of the chats it wrote after the commit. | `PushTransaction`, `lookup_chat` |
| `uuid7.py` | UUIDv7 identity helpers (the sync identity of a row). | `new_uuid7`, `is_uuid7` |

## 🧩 Architectural Context
*   **Dependencies:**
    - `sqlite3`: Underlying relational database engine.
    - `backend.config`: Configuration for database paths and cache TTLs.
    - `backend.logging`: Detailed auditing for database and cache operations.
*   **Flow:**
    1. **Initialization:** On application startup, `init_db()` ensures the SQLite schema is up-to-date and performs any required data migrations. Step 17, `_migrate_sync_schema`, adds the sync columns, tables, triggers and change-log seed in one transaction (contract: `docs/sync.md`; schema and rollback: `docs/data.md`). Its test support is `tests/legacy_schema.py` and `tests/legacy_fixture.py` (a realistic previous-schema database). Step 18, `_migrate_provider_schema`, adds the admin-global `providers` and `provider_models` tables (`wrapper/provider_ops.py`; never synced; keys are stored as encrypted `v1.` tokens, see `docs/data.md`). Step 19, `_migrate_access_token_deletions`, adds `access_token_deletions`, the pending Access token deletions of signed-out devices (`wrapper/device_ops.py`; never synced).
    2. **Database Access:** Components use the `db` singleton. Methods called on `db` are resolved via mixins in the `wrapper/` directory.
    3. **Streaming Cache:** During active LLM generation, `ChatHandler` appends chunks to `response_cache`. This system uses a Write-Ahead Log (WAL) to ensure durability and supports multiple subscribers for a single stream.
    4. **Persistence Cache:** `cache_layer.py` provides row-level caching for high-frequency DB reads, reducing SQLite overhead.

## 🛠️ Usage & Conventions
*   **Patterns:** 
    - **Mixin Composition:** `DatabaseWrapper` inherits from multiple specialized classes (e.g., `ChatOpsMixin`, `MessageOpsMixin`) to keep the codebase modular and manageable.
    - **Cache-Aside:** High-volume data is read from the cache first, falling back to the database on a miss.
    - **Thread Safety:** Uses a hierarchy of locks (Global -> Table -> Row) to ensure consistency in a multi-threaded environment.
*   **Sync bookkeeping:** every wrapper write to `chats`, `messages`, `skills`, `personas` or `memories` runs in `BEGIN IMMEDIATE` and calls `sync_log` before `COMMIT`: a changed synced column bumps `rev` and stamps `field_ts` (diff-based, so internal columns such as `timestamp` or pointers log nothing); deletes are tombstones (`deleted_at`), never `DELETE`; `history_rev` bumps once per history-changing operation (edit; delete, which Stop and regenerate use to truncate; clear, which discard uses; chat delete), never on an append. Every read of these tables filters `deleted_at IS NULL` (guard: `wrapper/tests/test_tombstone_reads.py`). Messages of a temporary chat are not logged until it is saved.
*   **Conventions:** Never write raw SQL outside of this directory; always use the `db` wrapper to maintain schema abstraction. `messages.duration_ms` (tool call or turn time in milliseconds, nullable) is written by `add_message` / `add_tool_result` and `set_turn_duration`.
*   **Testing:**
    - **Local:** Unit tests in `tests/` verify caching logic, connection management, schema initialization, and the database wrapper.
    - **Run Command:** `EMBEDDING_URL="http://mock" AI_URL="http://mock" ./venv/bin/python3 -m pytest backend/database/tests/`
