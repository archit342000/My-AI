# Skills, personas and memories in sync

The three user-authored content entities that sync with the phone beside chats: **skills** (`skills`), **personas** (`personas`) and **memories** (`memories`, the user's facts and preferences). The protocol is `docs/sync.md`, the wire fields are `docs/sync-entities.md` and the settings and MCP definitions that share the write path are `docs/user-data.md`; this file states what is specific to these three. The web edits them under `/api/skills`, `/api/personas` and `/api/tools/preferences`; a device pushes them as entity items in the envelope lists `skills`, `personas` and `memories` and pulls them like any entity.

## Fields

| Entity | Field | Rule on a push |
|--------|-------|----------------|
| skill | `name` | required on create; already in the web's stored form (`normalize_skill_name`: trimmed, spaces to `-`, `/` removed), at most `USER_CONTENT_NAME_MAX_CHARS` (200) characters; unique per user among live rows |
| skill | `description` | required on create, not blank, at most `USER_CONTENT_TEXT_MAX_BYTES` (262144) bytes |
| skill | `instructions` | text, may be empty (default `""`), at most `USER_CONTENT_TEXT_MAX_BYTES` bytes |
| persona | `name` | required on create, not blank, at most 200 characters; unique per user, ignoring case and surrounding spaces |
| persona | `content` | required on create, not blank, at most 262144 bytes |
| persona | `is_default`, `research_mode`, `file_system_mode`, `browsing_mode`, `git_mode`, `code_execution_mode` | boolean (or 0 or 1); omitted on create: all 0 except `code_execution_mode` 1 |
| memory | `content` | required on create, not blank, at most 262144 bytes |
| memory | `tag` | required on create, not blank, at most 200 characters |

All fields are last-writer-wins. An unknown field (a skill's `files`, `bundle`, ...), a wrong type, a blank required value, a name the web would normalise (`"my skill"`) or a missing required field on a create is `rejected` with `invalid_request`; a value over a limit is `rejected` with `field_too_large`. Nothing of a rejected item is written and the other items apply. Required fields and the size limits are checked on **pushed fields only**: a stored row that predates them (a memory with an empty tag, a skill whose name the web would now normalise) still takes a push of an unrelated field, and the web routes keep their own checks. The two limits are configuration (`backend/config.py`); a device must also keep a whole push under `SYNC_PUSH_MAX_BODY_BYTES` (8 MiB, a larger body is `413` for the whole push, `docs/sync.md`), so it batches entity items below it.

The checks are pure functions in `backend/user_data/content_validators.py`. Skill names are never rewritten on push (a silent rewrite would leave the device and the server with different names); `normalize_skill_name` is the one copy of the web's rule and the skill routes call it too.

## Lifecycle

- **Create:** an item whose `uuid` (UUIDv7) is unknown to the caller inserts a row with `id` equal to the `uuid` (so the web lists and addresses it like any row), `rev` 1, a stamp for every field and `timestamp` set to the server's time (the web lists order by it). A `uuid` that belongs to a legacy server-made row of the same user is an update; one owned by another user is `rejected` with `uuid_conflict` and that user's row is untouched.
- **Update:** per-field last-writer-wins by `at` against the stored stamp (`docs/sync.md`, "Last-writer-wins"); `rev` + 1, `timestamp` and one change-log row only when a stored value changes. A web edit stamps the changed fields with the server time (`sync_log.finish`), so a device write whose `at` is older than that loses; a device `at` ahead of the server clock (clamped to `SYNC_CLOCK_SKEW_MS`) beats a web edit made before it. Last-writer-wins "by rev" means this: `rev` is the version counter, the stamps decide the fields.
- **Delete:** a tombstone (`deleted_at`, `rev` + 1) that wins whatever its `at`. Tombstones are **terminal** for all three entities (unlike a setting): a later item for a deleted `uuid` is `ignored` with `entity_deleted`. A skill or persona name is free again once its row is tombstoned. Deleting an unknown or already deleted item is `tombstoned`, nothing written.

## Names

A skill or persona push that would leave two live rows of one user with the same name is `ignored` with `name_conflict` and nothing of that item is written (the device renames and pushes again); the rest of the push applies. Skill names compare exactly (the partial unique index of `docs/data.md`); persona names compare ignoring case and surrounding spaces (the web route's rule; a case-only rename of a persona's own name is accepted). The check runs only when the name is new or changes, inside the push transaction. A web persona create and a push of the same name at once can both commit: the web check is route-level and there is no index (the same web-web race exists today).

## Personas

- **Exclusive default.** At most one live persona per user is the default. A push that sets `is_default` to 1 and wins clears it on the user's other live personas in the same transaction, each as a write of its own: `rev` + 1, a stamp for `is_default` of `max(now, stored + 1)` (so an older device value for it loses), one change-log row with the pushing device. A pull delivers both. A rejected, ignored or `uuid_conflict` item clears nothing, and neither does a value that lost the comparison or a write of 0.
- **Independent mode flags.** The web forces `file_system_mode` and `browsing_mode` to 0 when `research_mode` is 1; the push does not. The five flags are independent fields, stored as sent, so a device can hold `research_mode` 1 with `browsing_mode` 1 until the next web edit of that persona normalises it.
- **`git_mode` and `code_execution_mode`** sync as stored flags. Nothing server-side reads `git_mode` from a persona: the admin gate on git stays on the chat request. The web persona routes never send these two, so a web edit keeps the stored values (`update_persona` takes None).

## Skills from Android

An Android skill is a folder (`SKILL.md` plus files); a My-AI skill is a name, a description and instructions. Only `name`, `description` and the `SKILL.md` body as `instructions` sync; bundle files, folder metadata and the rest of the front matter do not, and a pull overwrites only those three on the device. The contract defines no bundle files, so a pushed `files` or `bundle` field is `invalid_request`.

## Memories

A memory is prompt input (the chat handler reads all of a user's live memories). The model's own `add_user_preference` tool writes through the same logged path, so it is pulled with its tag and content. A device can write any memory text: the owner's own device, the same power the web has.

## Both paths agree

The web writes (`sync_log.snapshot` and `finish`) and the push writes (`sync_entity_tx.write_fields`) produce the same bookkeeping: `rev` moves only on a changed value, `field_ts` has a stamp for each changed field (all of them on create), one log row per change, tombstones through `deleted_at`. `backend/sync/tests/test_content_sync.py` runs the same change both ways and compares them.

## Decisions

Shared pure validators, not Pydantic: the base's request routes read the body with `read_json_object` and check it by hand, and a pushed item has no Pydantic layer, so one rule set serves both paths, as for settings and MCP definitions (`docs/standards/security.md`, `docs/standards/python.md`). Persona `name_conflict` extends the contract text (skills only) so a pushed persona cannot block the web's own rename check. The two content limits are configuration (`AGENTS.md`), unlike the fixed format limits of `docs/user-data.md`. The table options that make the write path serve these tables (`id_from_uuid`, `time_seconds`, `name_unique`, `exclusive_flag`) are in `backend/database/sync_entity_tx.py`.
