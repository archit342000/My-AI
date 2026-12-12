# Sync contract

The single entry point for how the phone (Android, Room) and the server (the hub) exchange chats and settings. Status: contract v1, written by
MA-118 and implemented by the stories in "Owners". It is normative: MUST and SHOULD are used as in RFC 2119. Companions (also normative):
`docs/sync-entities.md` (per-entity wire fields, which are last-writer-wins) and `docs/sync-device.md` (device auth, email sign-in, blobs, device turns).
Cite a section of this file, not a story. Schema: `docs/data.md`. Error shape: `docs/standards/api.md`.

## Model

The server is the hub: it owns the order of changes. A device keeps a local copy, **pulls** what changed after its cursor and **pushes** what it
created or edited offline. Push never overwrites history: a device whose view of a chat diverged from the server's gets a **fork**. All routes
are JSON over HTTPS, `snake_case`, under `/api/sync`; times are epoch milliseconds unless a field says otherwise.

## Ids

- Every synced row has `uuid`: a lowercase hyphenated UUIDv7 made by the creating side. Clients MUST send v7 (version nibble 7, variant 8-b), else `400 invalid_uuid` (a uuid in a push block makes that block `rejected` with `invalid_uuid`).
- Integer ids are internal. The one exception is a message's `ord` (`messages.id`): read-only, orders messages within a chat.
- A chat also has `id`, the id used in REST paths (`/api/chats/<id>/...`) and as `chatId`. A chat a device creates gets `id = uuid`; older chats keep their `id`. A device MUST use the pulled `id` in paths.
- `uuid` is unique across the whole table. A pushed uuid owned by another user makes that block or item `rejected` with `code: uuid_conflict` and no other detail.
- Settings have no uuid; their identity is `key` (per user).

## Entities

`chat`, `message`, `skill`, `persona`, `memory`, `setting`, `mcp_server`. Each row belongs to one user (`user_id`; a message through its chat). Rows of
another user are never returned or touched. Temporary chats (`is_temporary = 1`) and their messages are not synced until saved; saving logs them.
Not synced (server-internal): files and collections, artifacts, sub-agent rows, clipboard, code history, workspaces, `system_settings`.

## rev and tombstones

- `rev` is an integer starting at 1, +1 on every accepted write of that row that changes a stored value (a write of an equal value only moves the field stamp, as for chat metadata and for settings and MCP definitions, `docs/user-data.md`). Only the server assigns it, in the same transaction as the write.
- `deleted_at` (epoch ms, null when live) marks a tombstone. The row is kept and still pulled. Tombstones are never purged in v1 and are terminal: no undelete (create a new uuid). Exception: a setting has no uuid, so a web write for a tombstoned `key`, or a push of `fields` whose `at` is newer than the tombstone's, revives it (rev + 1, `deleted_at` null, the old value and stamps dropped, one log row); an older `at` is `ignored` with `entity_deleted`.
- Deleting a chat tombstones the chat and all its live messages in one transaction (each gets a rev bump and a log row). A tombstone beats any concurrent edit.
- The server writes nothing into a tombstoned chat: a running turn is stopped when its chat is deleted, and Stop rollbacks, web edits and turn writes to it are refused.
- `chats.history_rev` bumps on any change to a chat's live message set other than a pure append (tombstone, in-place edit, truncation, regenerate, Stop rollback). Appends and metadata changes do not bump it.

## Change log and cursor

Table `sync_changes`: `seq` (monotonic), `user_id`, `entity`, `ref` (uuid, or a setting's key), `chat_uuid` (messages), `rev`, `origin_device_id`,
`changed_at`, `nonce`. One row per accepted write that changes a stored value, written in the same transaction as the write; SQLite has one writer, so seq order is commit order.
The migration seeds one row per existing live row (chats first, then their messages, then skills, personas, memories), so a new device's first pull is the same call as any other.

- `nonce` is 8 random bytes (hex), made when the row is inserted.
- The **cursor** is the opaque string `<seq>.<check>`; `check` is the first 8 hex characters of sha256 of `<seq>:<nonce>` of that row. `"0"`, `""` or no cursor means from the start. Devices store it and send it back unchanged.
- Pull answers `409 cursor_invalid` when the cursor's seq is above the head, its row does not exist, or its `check` does not match the stored row: the owner restored the database from a backup, so the device's cursor is from another history. The device then discards the cursor and pulls from the start in **snapshot mode**: it applies every pulled row regardless of its stored `rev` (the restored history has lower revs), and when the pull ends (`has_more` false) it deletes every locally stored server-synced row that the pull did not deliver (ghosts of the lost history), except rows still referenced by its outbox. Its unpushed outbox is kept and pushed normally afterwards (the fork rule absorbs divergence).

## Pull

`GET /api/sync/pull?cursor=<c>&limit=<n>`. `limit` counts log rows (default 200, max 500, larger is clamped; not an integer is `400 invalid_request`).

Per page the server selects the user's log rows after the cursor, keeps only the newest per (entity, ref), and returns the current state of each. Order inside a page: chat objects first (seq order), then every other entity in seq order, so a chat precedes its messages.

```json
{"changes": [{"entity": "chat", "uuid": "0193a1b2-c3d4-7e5f-8a6b-7c8d9e0f1a2b", "id": "0193a1b2-c3d4-7e5f-8a6b-7c8d9e0f1a2b", "rev": 2, "deleted_at": null, "title": "Trip plan", "history_rev": 1},
             {"entity": "message", "uuid": "0193a1b2-c3d5-7000-9111-222233334444", "chat_uuid": "0193a1b2-c3d4-7e5f-8a6b-7c8d9e0f1a2b", "ord": 41, "rev": 1, "deleted_at": null, "role": "user", "content": "Hi"}],
 "next_cursor": "57.9f3a01bc", "has_more": false, "server_time": 1765000000000}
```

- `changes[]` carries the full wire object of `docs/sync-entities.md` plus `entity`, `rev`, `deleted_at`. `next_cursor` is the cursor of the last log row consumed; with nothing new it equals the request cursor (`"0"` stays `"0"`).
- A client upserts by uuid and applies a change only when its `rev` is greater than the stored one. A change superseded between pages arrives once, later, with its newer rev.
- Pages are self-contained: when a page holds a message whose chat's newest log row lies beyond the page, the server also puts that chat's current object in the page, before its messages (it comes again later at its own seq; harmless, clients apply by rev). A client with foreign keys applies a page top to bottom, and it can persist the cursor after every page. A page holds at most 2 x `limit` changes.
- A log row whose entity row no longer exists (hard-deleted by code older than MA-119) is returned as a tombstone stub: `entity`, `uuid` or `key`, `chat_uuid` (messages), `deleted_at` = server time, `rev` = logged rev + 1, `purged: true`.

## Push

`POST /api/sync/push`. One JSON object: `push_id` (UUIDv7, required), `chats` (chat blocks), `entities` (lists `skills`, `personas`, `memories`, `settings`, `mcp_servers`).

```json
{"push_id": "0193a1b2-c3d8-7000-8111-222233334447",
 "chats": [{"uuid": "0193a1b2-c3d4-7e5f-8a6b-7c8d9e0f1a2b",
            "base": {"head_uuid": "0193a1b2-c3d5-7000-9111-222233334444", "history_rev": 1},
            "parent_uuid": "0193a1b2-c3d5-7000-9111-222233334444",
            "messages": [{"uuid": "0193a1b2-c3d6-7000-a111-222233334445", "role": "user", "content": "And then?", "created_at": 1765000001000}],
            "tombstones": [], "meta": {"title": {"v": "Trip plan", "at": 1765000001000}}}],
 "entities": {"skills": [], "personas": [], "memories": [], "settings": [], "mcp_servers": []}}
```

**Chat block** fields: `uuid`; `base` (null for a chat the server has not seen, else `head_uuid`, the last live message the device had synced (null for an empty chat), and `history_rev` it had synced); `parent_uuid` (the message the first pushed message follows in the device's view: `base.head_uuid` for a pure append, an earlier message when the device edited, regenerated or stopped and so truncated its history, null at chat start); `messages` (new live messages in order); `tombstones` (the full set of message uuids the device deleted by an in-place delete, so deleting message k lists k and every later message removed; messages cut off by `parent_uuid` need not be listed); `meta` (chat field to `{v, at}`). A block with `"deleted": true` (with its `uuid`; `base` and the other fields are ignored) deletes the chat: see below.
**Entity item** (skills, personas, memories, mcp_servers by `uuid`; settings by `key`): `fields` (name to `{v, at}`; creates the row when unknown) and optional `delete` (`{at}`, a tombstone).

**Whole push.** It is validated, then applied in ONE transaction; a failure rolls every block back. The one exception is `deleted` blocks: they run first, each on its own (they stop the turn and clean files, which the transaction cannot), and are idempotent, so a replay after a later failure is safe. A delete whose turn does not stop in time answers the whole push `409 turn_active` (nothing else applied); the device retries the same `push_id`. An unusable envelope (bad JSON, missing or non-v7 `push_id`, body or count limits, the same chat uuid in two blocks, the same message uuid twice anywhere in the push, two items for one entity ref) fails the whole push with `400 invalid_request` or `413`, so a retry never fails halfway. Such a `4xx` is not retryable: the device stops pushing, shows the error and keeps its outbox. Everything below is decided against the chat's state BEFORE the block changes anything (`head` = last live message by id).

**Per block, in order.**
1. Validate: a chat uuid or message uuid owned by another user, a `parent_uuid` that is neither null nor a message of that chat, a uuid that is not a UUIDv7, or an oversized field, or known pushed messages after new ones in `messages`, makes the block `rejected` with `code` (`uuid_conflict`, `invalid_uuid`, `invalid_request`, `field_too_large`). Other blocks still apply; the HTTP status stays `200`. A rejected block is not retryable: the device parks it, shows the user and never drops it silently.
2. Classify the pushed messages: known (uuid already in this chat, tombstoned ones included: a deleted message is never resurrected), elsewhere (uuid in another chat of the user), new. A block mixing elsewhere and new messages is `exists_elsewhere`, never partly applied.
3. Outcome:
   - `"deleted": true` on a live chat: `deleted`. The chat and its live messages are tombstoned. **Delete wins**: it applies even if the chat changed remotely since the base; there is no fork for a delete. On an already tombstoned chat: `deleted`, nothing written.
   - `"deleted": true` on an unknown chat: the server records a tombstoned chat for the uuid (nothing else is created) and answers `deleted`; later blocks for that uuid get `chat_deleted`. `messages` of a deleted block are ignored.
   - chat unknown: `created` (chat made with the pushed uuid, messages appended, `meta` applied; `base` and `parent_uuid` are ignored, so a chat is recreated after a database restore); if any message is elsewhere: `exists_elsewhere`, nothing created.
   - chat tombstoned (otherwise): `chat_deleted`, nothing written. The device drops its pending entries for the chat, keeps the unsynced messages locally, tells the user, and may resend them under a new chat uuid.
   - any message elsewhere: `exists_elsewhere`, `moved_to` names the chat holding the uuid (a replay of a block that forked), nothing written.
   - no new messages: `unchanged` when nothing was written, else `appended` (tombstones and `meta` applied).
   - new messages and the block is clean: `appended`; otherwise `forked`. **Clean** means: if some pushed messages are known (a resend under a new push_id), the live head equals the last live known pushed message (`history_rev` and `base` are ignored); if none are known, `base` is not null, `base.head_uuid` equals the head (null equals null for an empty chat) and `base.history_rev` equals the chat's `history_rev`. A block is never clean while a turn runs on the chat (or a send holds its turn): it forks, so a push never lands inside a live turn.
4. Effects for `created`, `appended`, `unchanged`: apply `tombstones` (live messages of this chat; others ignored) and `meta`; for `appended` with `parent_uuid` not the head, first tombstone the live messages after `parent_uuid` that are not known pushed messages; then append the new messages. `history_rev` goes +1 once per block that tombstoned anything.

## Fork

(`parent_uuid` in a push block is the device's view anchor; the message field `parent_uuid` of `docs/sync-entities.md` is the turn anchor. They are different fields.)

When a block is not clean the server creates a new chat: UUIDv7 made by the server, `forked_from` = the original chat's uuid, `fork_point` = uuid, in the original, of the last shared message (the attach point: `parent_uuid`, or the last known pushed message; the nearest earlier live message when that is not live; null at chat start). It copies the original's live messages up to and including `fork_point`, leaving out messages in `tombstones`, as new rows with new server-made uuids; copies only the original's user-editable LWW metadata and the persona snapshot (a fork is not assigned to a workspace or folder) and applies the block's `meta` on top; appends the pushed messages with their own uuids. On a fork the block's `tombstones` are NOT applied to the original and the original never receives the pushed messages. The fork is never tombstoned.
Server turns write rows the device has not pulled, so the head then differs from the device's base and a push forks. To keep that rare a device MUST pull to `has_more=false` immediately before pushing to a chat; a fork in the remaining race is the expected, harmless result. A device keeps at most one unacknowledged push touching a given chat and MUST resend an unacknowledged push with the same `push_id` before newer content; it drops an outbox entry only after the response. Known limitation: the copied prefix shows the server's current content of those messages.

## Push response

`200`: `push_id`, `results` (per chat block, request order), `entities` (per item), `server_time`. There is no cursor in the response: the device keeps its pull cursor and its own changes come back through pull (harmless, applied by rev).

```json
{"push_id": "0193a1b2-c3d8-7000-8111-222233334447",
 "results": [{"chat_uuid": "0193a1b2-c3d4-7e5f-8a6b-7c8d9e0f1a2b", "outcome": "forked", "history_rev": 1, "head_uuid": "0193a1b2-c3d5-7000-9111-222233334444",
              "accepted": [{"uuid": "0193a1b2-c3d6-7000-a111-222233334445", "ord": 44, "rev": 1}],
              "fork": {"uuid": "0193a1b2-c3d7-7000-b111-222233334446", "id": "0193a1b2-c3d7-7000-b111-222233334446", "forked_from": "0193a1b2-c3d4-7e5f-8a6b-7c8d9e0f1a2b",
                       "fork_point": "0193a1b2-c3d5-7000-9111-222233334444", "head_uuid": "0193a1b2-c3d6-7000-a111-222233334445", "history_rev": 1,
                       "prefix": [{"from": "0193a1b2-c3d5-7000-9111-222233334444", "to": "0193a1b2-c3d9-7000-8111-222233334448"}]}}],
 "entities": {"skills": [{"ref": "0193a1b2-c3da-7000-8111-22223333444a", "outcome": "ignored", "rev": 3, "reason": "name_conflict"}]}, "server_time": 1765000002000}
```

- Block result: `chat_uuid`, `outcome` (`created`, `appended`, `forked`, `unchanged`, `deleted`, `chat_deleted`, `exists_elsewhere`, `rejected` with `code`), `history_rev` and `head_uuid` of that chat as it is now, `accepted` (message `uuid`, `ord`, `rev`; for `forked` the rows in the fork), `moved_to` (exists_elsewhere; the device pulls it), `id` (created; equals the uuid), `fork` (forked).
- For `forked` the device re-homes its unsynced messages onto `fork.uuid`, stores only the fork's `head_uuid` and `history_rev` as that chat's base (never the top-level ones, which describe the original it has not pulled), remaps `parent_uuid` and `tombstones` of queued entries through `prefix`, and works in `fork.id`. A base is read when a push is built, not when a message is queued.
- Item result: `ref`, `outcome` (`accepted`, `ignored`, `tombstoned`, `rejected`), `rev`, and `reason` when ignored (`name_conflict`, `entity_deleted`) or rejected (`not_supported`: the server has no handler for that list yet), or `code` when rejected for the item itself (`invalid_request`, `field_too_large`, `uuid_conflict`; nothing of it is written). An item whose fields all lose the comparison is `accepted` with the server's `rev`; the device sees the winner through pull. Deleting an unknown or already deleted item is `tombstoned`.
- A failure while applying (`5xx`) rolls the whole push back and stores nothing under the `push_id`; the client replays the same `push_id`.

## Replay

Table `sync_pushes` (`user_id`, `push_id`, `request_sha256`, `response_json`, `created_at`), kept 30 days (a user's rows older than that are deleted by that user's next new push). `sync_changes` is never pruned in v1: cursors depend on its rows. The request hash is the sha256 of the canonical JSON of the body (sorted keys, compact), so a client that re-serialises an entry still replays. The same `push_id` with the same request hash returns the stored response with `200` and header `Idempotent-Replay: true` and writes nothing; with a different hash it is `409 push_id_reuse`. Two requests with one `push_id` serialise on the single writer; the second gets the stored response (delete blocks run before that point, so a concurrent request with the same `push_id` and another body may apply its deletes before it is refused). Beyond the key, message uuids make most expired replays harmless (`exists_elsewhere`), and entity items are state-based. Known limitation: a replay older than the retention whose rows were hard-deleted on the server re-creates them.

## Last-writer-wins

Mutable fields of chat metadata, skills, personas, memories, settings and mcp_servers are sent as `{v, at}` (client epoch ms; the server clamps `at` to server time + 5 minutes). The server keeps per-field times in `field_ts` (JSON) and accepts a field only when `at` is strictly greater than the stored time (a tie keeps the server value). Identity, owner, `rev`, `history_rev`, `forked_from`, `fork_point` and `created_at` are server-only or immutable. A message's content is immutable from a device (a device edit is tombstone + new message); the server may edit a message in place (web edit), bumping its rev; clients overwrite by rev. Skill names stay unique per user among live rows: a colliding pushed skill is `ignored` with reason `name_conflict` (the client renames and re-pushes); personas do the same, ignoring case and surrounding spaces (`docs/sync-content.md`).

## Errors

Body `{"error": "<short message>", "code": "<machine code>", "details": {...}}` (`details` optional). Clients decide by `code`; they retry `429`, `5xx` and `409 turn_active` with backoff (same `push_id`) and never other `4xx`. Responses of the app-wide session authentication (`401`, `403`) keep the plain `error` body, decide by status; the device-token path answers `403` with `code: device_revoked`.

| Status | `code` | Meaning |
|--------|--------|---------|
| 400 | `invalid_request` | malformed body, non-integer `limit`, malformed cursor |
| 400 | `invalid_uuid` | a uuid that is not a lowercase UUIDv7 |
| 400 | `hash_mismatch` | blob body does not match the sha256 in the path |
| 403 | `device_revoked` | the device token was revoked |
| 403 | `bad_origin`, `invalid_nonce` | `POST /api/devices/enroll` (email sign-in, `docs/sync-device.md`): not this app's `Origin`, or a missing, used, expired or foreign nonce |
| 404 | `not_found` | unknown, or another user's, blob or chat |
| 409 | `cursor_invalid` | pull cursor from another history: pull from the start |
| 409 | `push_id_reuse` | same `push_id`, different request |
| 409 | `turn_active` | a delete block's chat has a turn that did not stop in time; retry the same `push_id` |
| 409 | `duplicate_message` | a turn start repeats a message uuid of any chat |
| 413 | `payload_too_large` | body, counts or blob over the limits |
| 429 | `rate_limited` | over a limit (also the sign-in enrol limit); `Retry-After` in seconds |
| 503 | `signin_not_configured`, `device_not_added` | `POST /api/devices/enroll`: sign-in is not configured on the server, or Cloudflare did not create the phone's service token (no device stored; open the sign-in page again) |
| 500 | `server_error` | unexpected failure; the push rolled back |

Per-block and per-item `code` values inside a `200` push result: `uuid_conflict`, `invalid_uuid`, `invalid_request`, `field_too_large`. A malformed pull `cursor` or `limit` is `400 invalid_request`: the device discards the cursor and pulls from the start.

## Limits

| Limit | Value |
|-------|-------|
| Push body | 8 MiB |
| Chat blocks per push | 100 |
| Messages per push | 500 |
| Entity items per push | 500 |
| Message text field, `tool_calls` or `attachments` JSON, chat `meta` string | 1 MiB |
| Pull `limit` | default 200, max 500 |
| Blob | `SYNC_BLOB_MAX_BYTES`, default 25 MiB |
| Push log retention | 30 days |

Over a count or body limit: `413 payload_too_large`. One oversized field: a `rejected` block with `field_too_large`.

## Blobs, sign-in and device turns

Summarised here, specified in `docs/sync-device.md`: attachments are content-addressed blobs (`PUT/GET/HEAD /api/sync/blobs/<sha256>`, owner-scoped, `404` for a foreign hash); the sign-in payload is JSON with `v`, `base_url`, the `access` Client ID and secret of the device's own Cloudflare Access service token (one per sign-in), the device token and a name, shown once, delivered in the URL fragment after email sign-in; a device starts a server turn with `POST /v1/chat/completions` carrying the chat `id` and a client-made user message `uuid`, reattaches with `GET /api/chats/<id>/stream` and stops with `POST /api/chats/<id>/stop`.

## Owners and compatibility

| Section | Built by |
|---------|----------|
| Schema, ids, tombstone columns | MA-118 (`backend/database/init_db.py`) |
| Write paths log changes, tombstones, uuids | MA-119 |
| Device auth, sign-in | MA-120, MA-138, MA-139 |
| Pull and cursor | MA-121 |
| Push, fork, replay | MA-122 |
| Blobs | MA-125 |
| Device side (Room, outbox) | AC-55 to AC-58, AC-62 |

New optional fields and new codes may be added without notice; clients ignore unknown fields. A changed meaning needs a new path or, for the sign-in payload, a new `v`.
