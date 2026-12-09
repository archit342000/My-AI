# Sync device contract

Companion of `docs/sync.md`: how a phone authenticates and pairs, how attachments move, and how it runs a turn on the server. Normative.

## Device authentication

Every request from a device carries three headers:

| Header | Meaning |
|--------|---------|
| `CF-Access-Client-Id` | Cloudflare Access service-token id; consumed by Cloudflare, not by the app |
| `CF-Access-Client-Secret` | the service-token secret; consumed by Cloudflare |
| `Authorization: Bearer <device token>` | identifies the device and its user |

- Device token: `mai_dev_` + 43 base64url characters (32 random bytes). Only its sha256 hex is stored (`devices.token_hash`); the token is shown once.
- `POST /api/devices` (JSON `{"name": "<label>"}`, an authenticated web session) returns `201` with the pairing payload plus a top-level `link` (the pairing link below) once. `GET /api/devices` lists devices (never a token or secret). `DELETE /api/devices/<id>` revokes at once; later requests with that token get `403 device_revoked`.
- The pairing endpoint returns the service-token secret only over an authenticated session and never logs it.

## Pairing payload

JSON, shown once at pairing:

```json
{"v": 1, "base_url": "https://my-ai.example.com", "access": {"client_id": "abc123.access", "client_secret": "secret-shown-once"},
 "device": {"id": "0193a1b2-c3db-7000-8111-22223333444b", "token": "mai_dev_EXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLE0"}, "name": "Pixel 9"}
```

| Field | Meaning |
|-------|---------|
| `v` | payload version, `1`. A client MUST refuse an unknown `v` |
| `base_url` | the server's public HTTPS base URL |
| `access.client_id`, `access.client_secret` | Cloudflare Access service token |
| `device.id`, `device.token` | the device row id (UUIDv7) and its bearer token |
| `name` | the device's label |

The **pairing link** is `myai://pair?p=` followed by the base64url (no padding) encoding of the UTF-8 payload JSON. The **QR code** encodes exactly that link. The secret and the token are never logged and never returned again.

### Pairing errors

| Status | `code` | Meaning |
|--------|--------|---------|
| 400 | `invalid_request` | missing, empty or over 80 characters `name`, or a body that is not a JSON object |
| 503 | `pairing_not_configured` | the server has no Cloudflare Access service token configured, so it cannot issue a pairing payload |

## Blobs

Attachments are content-addressed and owner-scoped (primary key user + sha256). A message's wire `attachments` carry `sha256`, `name`, `size`, `mime_type`; `file_id` stays internal.

| Request | Answer |
|---------|--------|
| `PUT /api/sync/blobs/<sha256>` raw body, `Content-Type` kept | `201` first time, `200` when already stored for this owner; `400 hash_mismatch` when the body's sha256 differs; `413 payload_too_large` over `SYNC_BLOB_MAX_BYTES` (default 25 MiB) |
| `GET /api/sync/blobs/<sha256>` | the bytes; `404 not_found` for an unknown or another user's hash (no existence oracle) |
| `HEAD /api/sync/blobs/<sha256>` | `200` or `404` |

A malformed hash is `400 invalid_request` on `PUT` and `404 not_found` on `GET`/`HEAD`. Every repeat `PUT` still reads and verifies the body. Downloads are forced (`Content-Disposition: attachment`, `nosniff`, sandbox CSP) and carry `ETag` = the sha256. Blobs are stored per owner, never shared across users, and not deleted with messages; there is no quota.

A device uploads a message's blobs before it pushes the message. A message whose blob the server does not hold is still accepted; the attachment shows as missing until uploaded.

## Device turns

A device can ask the server to run a chat turn. The stream is for display only; the server writes the rows and the device receives them through pull, never through its outbox.

1. **Start:** `POST /v1/chat/completions` with `chatId` (the chat's `id`), `model` and `messages` whose last element is the user message plus a client-made `uuid`. The server stores that uuid as the message uuid. A repeated uuid in that chat returns `409 duplicate_message` and starts nothing; the client reattaches or pulls.
2. **Stream:** the existing SSE (`docs/standards/api.md`). A turn finishes even if the phone disconnects.
3. **Reattach:** `GET /api/chats/<id>/stream`; `204` when no turn runs.
4. **Stop:** `POST /api/chats/<id>/stop`. Its rollback arrives as tombstones on the next pull.
5. **Ordering:** a device MUST get the chat's outbox acknowledged (or empty) before starting a turn on that chat, because a turn start is newer content and moves the head.
6. **Device engine:** a chat with `model_engine` `device` is never run by the server. Edge AI Core turns run on the phone and are pushed like any other messages.
