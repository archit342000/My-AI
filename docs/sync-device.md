# Sync device contract

Companion of `docs/sync.md`: how a phone signs in and authenticates, how attachments move, and how it runs a turn on the server. Normative.

A phone syncs only through the owner's email account: it signs in (below) and syncs. There is no code, QR code or link to enter, and no route that creates a device other than the sign-in enrolment.

## Device authentication

Every request from a device carries three headers:

| Header | Meaning |
|--------|---------|
| `CF-Access-Client-Id` | the Client ID of the device's own Cloudflare Access service token; Cloudflare checks it, and the app checks that the JWT's claim equals it |
| `CF-Access-Client-Secret` | that service token's secret; consumed by Cloudflare |
| `Authorization: Bearer <device token>` | identifies the device and its user |

- Device token: `mai_dev_` + 43 base64url characters (32 random bytes). Only its sha256 hex is stored (`devices.token_hash`); the token is shown once, in the sign-in payload. It keeps the phone signed in offline; an Access session expires, so it is never used for sync.
- Service token per device: each sign-in creates the phone's own Access service token (named `my-ai-device-<device id>`), and the device row stores its Cloudflare id and Client ID. A device request is accepted only when the service-token claim of the Access JWT (`DEVICE_ACCESS_CLAIM`, default `common_name`, which carries the Client ID) equals the Client ID stored for that device. Another token of the account, or a device row with no stored Client ID (created before per-device tokens), is `401` on the device path, never served by the browser path.
- Devices are created only by the sign-in enrolment below. `GET /api/devices` lists the caller's devices (never a token or secret) and `DELETE /api/devices/<id>` signs one out at once; both are browser-only (`403` for a device). `POST /api/devices` does not exist (`405`).
- `POST /api/devices/me/signout` (device path only, no body) signs out the calling device: its row is revoked and the same token gets `403 device_revoked` from the next request; a response already streaming finishes. The client then discards its token.
- Signing out (either route) also removes Access for that phone: after the revoke, the app deletes the device's own service token at Cloudflare, so Cloudflare refuses its next request before the app (an Access `403` page or a redirect to the login page, with no JSON `code`); other phones keep working. Clients must treat a refusal of that kind for a signed-in device as signed out, like `device_revoked`. If Cloudflare cannot delete the token at once, the sign-out still succeeds and the app retries the deletion (`docs/cloudflare-access.md`, part 6); meanwhile the app itself refuses the device (`403 device_revoked`).

| Status | Body | Meaning |
|--------|------|---------|
| 200 | `{"success": true}` | signed out |
| 403 | `{"error": "Forbidden"}` | a browser session called it |
| 403 | `{"error": "Forbidden", "code": "device_revoked"}` | the device was already signed out (refused before the route) |
| 404 | `{"error": "Device not found"}` | the device row vanished between authentication and the call (a race; an unknown token is `401` before the route) |

- The sign-in payload holds the device's service-token secret; it is returned only over an authenticated browser session and never logged.

## Sign-in payload

JSON, shown once at sign-in, delivered in the done URL fragment:

```json
{"v": 1, "base_url": "https://my-ai.example.com", "access": {"client_id": "abc123.access", "client_secret": "secret-shown-once"},
 "device": {"id": "0193a1b2-c3db-7000-8111-22223333444b", "token": "mai_dev_EXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLE0"}, "name": "Pixel 9"}
```

| Field | Meaning |
|-------|---------|
| `v` | payload version, `1`. A client MUST refuse an unknown `v` |
| `base_url` | the server's public HTTPS base URL |
| `access.client_id`, `access.client_secret` | this device's own Cloudflare Access service token (a new one for every sign-in) |
| `device.id`, `device.token` | the device row id (UUIDv7) and its bearer token |
| `name` | the device's label |

The fragment is the base64url (no padding) encoding of the UTF-8 payload JSON. The secret and the token are never logged and never returned again.

## Email sign-in enrolment

The app opens a WebView, the user signs in through Cloudflare Access with their email (a browser identity), and the app receives the payload in a URL fragment with no further step. The device syncs with its device token afterwards. Signing in is the owner's decision made by opening the page: there is no confirm step.

- **Entry:** `GET <base_url>/device-signin?name=<url-encoded device name>`. `name` is required, trimmed, 1 to 80 characters. A device-path request gets `403 {"error": "Forbidden"}` on every sign-in route; a client MUST NOT send an `Authorization` header from the WebView.
- **Page** (`200`, HTML): only the My AI mark and name and "Signing you in…" with three working dots (no email, device name, button or link). It holds a one-time nonce and never a payload; its script posts the nonce at once. An error renders a message and the page navigates at once to `/device-signin/done#error=<code>`: `400 invalid_request` (bad or missing `name`), `503 signin_not_configured`, `429 rate_limited`. When the enrol answer is `device_not_added`, the script first opens `GET /device-signin/error?code=device_not_added` (`503`, "This phone could not be added just now. Try again in a minute."), which navigates the same way at once; any other `code` there is `404` with the generic page.
- **Enrol:** the page posts `{"nonce": "<nonce>"}` as `application/json` to `POST /api/devices/enroll` (same origin, `credentials: same-origin`). `201` returns the payload plus one more field, `fragment` (the encoded payload). The device is stored with `via: signin`, listed in Settings and signed out there like any other.
- **Enrol errors** (`{"error": "<fixed text>", "code": "<code>"}`):

| Status | `code` | Meaning |
|--------|--------|---------|
| 400 | `invalid_request` | not a JSON object, or a missing, empty or non-string nonce |
| 403 | `bad_origin` | no `Origin` header, or not this app's origin |
| 403 | `invalid_nonce` | unknown, used, expired, or another user's |
| 429 | `rate_limited` | over the per-user limit; carries `Retry-After` |
| 503 | `signin_not_configured` | `PUBLIC_BASE_URL`, `CF_ACCOUNT_ID` or the `CF_ACCESS_API_TOKEN` secret is not configured on the server |
| 503 | `device_not_added` | the phone's Access service token could not be created (Cloudflare failed or timed out); no device was stored and the nonce is used: open the page again |

A device-path caller gets `403 {"error": "Forbidden"}` without a code.
- **Nonce rule:** one use, `DEVICE_SIGNIN_NONCE_TTL_SECONDS` (300), bound to the user and to the device name of the sign-in request (the stored name is that one, never one from the POST). In memory: a server restart invalidates open pages. An error that happens before the nonce is checked (`bad_origin`, `invalid_request`, `rate_limited`, `signin_not_configured`) leaves it valid; `device_not_added` comes after it was used. Page loads and enroll posts share the per-user limit `RATE_LIMIT_DEVICE_ENROLL_PER_MINUTE` (10); one sign-in uses two hits.
- **Done URL:** `GET /device-signin/done` is a static "You can return to the app" page with no script that never reads the fragment. The page navigates there with `location.replace`, and the app MUST intercept that navigation before it loads and discard it from history (a desktop browser would keep it). The fragment is one of:

| Fragment | Meaning |
|----------|---------|
| `#<base64url>` | the unpadded base64url of the compact UTF-8 payload JSON (it starts with `ey` and has no `=`); refuse an unknown payload `v` |
| `#error=<code>` | `invalid_request`, `signin_not_configured`, `rate_limited`, `invalid_nonce`, `bad_origin`, `forbidden`, `device_not_added` (try again in a minute), `network` (the request failed or took over 20 s; the nonce may still have been used) or `server_error` (anything else); treat an unknown code as generic |

- There is no `#cancelled`: a closed or abandoned WebView is the app's own cancel.
- `GET /api/devices` rows carry `via`: `signin` for every new device, `pairing` only on rows created before email-only sign-in. Rows created before per-device service tokens (either kind) have no stored Client ID and are refused on the device path; sign the phone in again and sign the old row out in Settings. A reload of the page signs in a second device with the same name (each load is one nonce); the user signs the duplicate out in Settings. If the phone loses the response after the server created the device, the user signs that row out in Settings.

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
