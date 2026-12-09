# Cloudflare Access service token for phones

Owner's guide: let a paired phone through Cloudflare Access without a browser login. A phone needs two things, and the app refuses it
if either is missing: a **service token** (Access lets the request in and signs a JWT) and a **device token** (the app learns which
user and device it is, `docs/sync-device.md`). Rules and rationale: `docs/standards/security.md`, Authentication. Checklist per
release: `docs/deploy-sync.md`.

Status: the claim set of a service-token JWT is **not verified**. The app expects the claim named by `DEVICE_ACCESS_CLAIM` (default `common_name`); part 4 shows how to check
it on your own Cloudflare account. Until you have done it, treat pairing as untested.

## 1. Create the service token

1. Cloudflare Zero Trust dashboard, Access controls, Service credentials, Service Tokens, Create Service Token.
2. Name it (for example `my-ai-phones`) and pick a duration. A token that expires stops every phone at Access; note the date.
3. Copy the **Client ID** and **Client Secret** now. The secret is shown once.

## 2. Add a Service Auth policy

1. Open the existing Access application that protects My-AI (the one whose AUD tag is `CF_ACCESS_AUD`).
2. Add a policy with the action **Service Auth** that includes the service token from part 1. Keep the existing human policy as it is.
3. Do **not** turn on the application option that reads the token from a single `Authorization` header: the phone sends its device
   token in `Authorization`, so the two would clash.

A Service Auth policy admits only the holders of that token, not other people, so the "keep the Access policy owner-only" rule in
`docs/standards/security.md` still holds. Each holder also needs a device token (part 5).

## 3. Give the app the token and the public URL

| Setting | Where | Value |
|---------|-------|-------|
| `SYNC_ACCESS_CLIENT_SECRET` | file `secrets/SYNC_ACCESS_CLIENT_SECRET` (Docker secret) | the Client Secret |
| `SYNC_ACCESS_CLIENT_ID` | compose environment (shell or `docker/.env`) | the Client ID; it is not a secret |
| `PUBLIC_BASE_URL` | compose environment | the public origin, for example `https://myai.architanand.dev` (https; no path; `http` only for localhost) |
| `DEVICE_ACCESS_CLAIM` | compose environment | optional; claim name that identifies the token, default `common_name` (part 4) |

- Run these commands from the repository root. Write the secret file by pasting it into an editor: `umask 077; ${EDITOR:-nano} secrets/SYNC_ACCESS_CLIENT_SECRET`.
  The container user must be able to read it (owner UID 1000, or `chmod 644`); otherwise the app falls back to the environment and pairing answers `503`.
  Never put the secret on a command line, in the compose file or in a chat.
- The file must exist before `docker compose up` (compose refuses to start without it; an empty file starts, and pairing answers `503`). It is declared twice in
  `docker/docker-compose.yml`: in the `app` service's `secrets:` list and in the top-level `secrets:` block. A missing mount is
  silent (`get_secret` falls back to the environment) and shows only as `503 pairing_not_configured` when you pair.
- Environment values and secrets are read when the app starts. After any change run `docker compose -f docker/docker-compose.yml up -d app`
  (it recreates the container with the new values; a plain `restart` keeps the old ones).
- The app stops at start if `PUBLIC_BASE_URL` is not a valid origin or `DEVICE_ACCESS_CLAIM` contains whitespace.

## 4. Verify the claim set and set `DEVICE_ACCESS_CLAIM`

The app finds the service token in a claim of the JWT that Access signs. Which claim that is has not been confirmed, so check it.
You need no paired device: the claim check runs before the device token is looked up.

1. Read the secret into a shell variable without echoing it, then call the app. The bearer is any text that starts with `mai_dev_`
   followed by 43 letters, digits, `-` or `_`:
   ```bash
   H=$(mktemp); chmod 600 "$H"   # headers in a file keep the secret out of the process list
   { echo "CF-Access-Client-Id: <client-id>"; printf 'CF-Access-Client-Secret: %s\n' "$(cat secrets/SYNC_ACCESS_CLIENT_SECRET)"
     echo "Authorization: Bearer mai_dev_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"; } > "$H"
   curl -is -H @"$H" https://<host>/api/me; rm -f "$H"
   ```
2. Read the newest events. `DATA_DIR` is `/app/backend/data` in the container:
   ```bash
   docker compose -f docker/docker-compose.yml exec app sh -c 'tail -n 5 /app/backend/data/logs/general/$(date +%Y%m%d)_events.jsonl'
   ```
   (`date` is in the container's timezone, `Asia/Kolkata`; use the file name of the day it shows if a log near midnight is missing.)
3. Read the result:
   - An event `auth_rejected` with `"reason": "MissingServiceClaim"` and `claim_names`: the token's JWT carries those claims but not the
     one the app looks for. Pick the claim that identifies the token (a stable name or id of the service token), set
     `DEVICE_ACCESS_CLAIM` to that **claim name** (not its value) as in part 3, recreate the container and repeat from step 1.
   - An event `auth_device_rejected` with `"reason": "unknown_device_token"`, and the answer `401`: the claim was found and the dummy
     bearer is simply not a device. This is the expected end state. Part 5 then confirms with a real device that `/api/me` returns its user.
   - `429` with `Retry-After`: too many failed tries in a minute (`RATE_LIMIT_DEVICE_AUTH_FAILURES_PER_MINUTE`, default 10); wait and repeat.
   - No new event after three tries that did not get a `429`: the request did not reach the app. Cloudflare refused it (check the
     Service Auth policy and the two `CF-Access-Client-*` header names) or the app is not running. A wrong id or secret is refused by Cloudflare, never by the app.
   - `auth_device_rejected` with `invalid_access_jwt`: Access let the request in without a service-token JWT for this application
     (wrong AUD or issuer, or the policy does not cover the path).
   The log never holds claim values, only claim names.
4. The `CF_Authorization` cookie of a browser login holds the human's claims, not the token's. Do not copy a claim from it.
5. Record the claim names you saw, and the claim name you set, on the MA-116 ticket so the claim set stops being unverified.

## 5. Pair a phone

1. In the web app, Settings, Devices, Pair a device. Give it a name (for example `Pixel 9`).
2. The dialog shows a QR code, the pairing link (`myai://pair?p=...`) and the payload once. They hold the device token and the
   service-token id and secret, so the phone needs nothing else. Close the dialog when done; nothing can show them again.
3. Scan the QR code or open the link on the phone.
4. If the dialog says pairing is not configured, one of `PUBLIC_BASE_URL`, `SYNC_ACCESS_CLIENT_ID` or the secret is empty (part 3).
5. **Email sign-in needs no QR:** the Android app can open `/device-signin` in a WebView, you sign in through Access with your email, confirm once, and the
   phone is enrolled as a device (`docs/sync-device.md`, Email sign-in enrolment). It still needs the service token and `PUBLIC_BASE_URL` from part 3,
   because the payload carries them. The `/device-signin` page must reach the browser unmodified: turn off Rocket Loader and auto-minify for the host
   (a rewritten script no longer matches the page's Content-Security-Policy hash and Allow does nothing).
6. A paired phone acts as your user with the role `user`, even when your account is an admin. Admin pages stay in the browser.
   Pairing, listing and revoking devices are browser-only; a phone gets `403` there.

## 6. Revoke and rotate

- **Revoke one phone** (lost or sold): Settings, Devices, Revoke, then Revoke device in the dialog. Its next request gets `403 device_revoked`; a response already streaming finishes.
- **Rotate the service token** (the phone may be read, or the token is near its end date):
  1. Create a new token (part 1) and add it to the Service Auth policy beside the old one.
  2. Put the new secret in `secrets/SYNC_ACCESS_CLIENT_SECRET` and the new id in `SYNC_ACCESS_CLIENT_ID`; recreate the app (part 3).
  3. Repeat part 4 step 1 with the new pair: expect `auth_device_rejected` / `unknown_device_token`.
  4. Pair each phone you still use again from the browser (the payload carries the new id and secret), then revoke the old devices.
  5. Delete the old token in Cloudflare last. Deleting it first is right only when the old secret is known to be exposed, at the price
     that every phone is refused at Access until it is paired again.

## 7. Troubleshooting

| Answer | Meaning | What to do |
|--------|---------|------------|
| Cloudflare page or `403` with no `code` and no event in the app log | Access refused the request | Check the policy, token duration and the two `CF-Access-Client-*` headers |
| `401` | JWT or device token invalid; the event `auth_device_rejected` has the reason | `invalid_access_jwt`, `missing_service_claim` (part 4), `malformed_device_token`, `unknown_device_token` (pair again) |
| `403` `device_revoked` | the device was revoked | Pair again; the old token never works again |
| `429` `Retry-After` | too many failed tries | Wait; valid and revoked devices are not counted |
| `503` `pairing_not_configured` | pairing needs all three settings | Part 3 |
| `409` `cursor_invalid` on pull | the owner restored a backup | The phone starts a fresh pull itself (`docs/sync.md`, Change log and cursor) |
