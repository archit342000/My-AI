# Deploy checklist for the sync release

Run through this for a release that brings device sync (or any release that changes the database schema). Normal release steps are in
`docs/release.md`; the reasons behind backup, migration and rollback are in `docs/data.md`; Cloudflare steps are in `docs/cloudflare-access.md`.
Run commands from the repository root on the host.

## Before the deploy

- [ ] **Back up** the whole `DATA_DIR` with the app stopped (`docs/data.md`, Backup and restore). Keep it until the smoke test passes.
- [ ] **Copy-test the migration** on a copy of the live database (the app may keep running):
  `umask 077; T=$(mktemp -d); sqlite3 <DATA_DIR>/chats.db ".backup $T/chats-copy.db"`, then
  `MYAI_REAL_DB_COPY=$T/chats-copy.db venv/bin/python -m pytest backend/database/tests/test_sync_migration.py`
  (it copies the file again and never opens the live one). Then `rm -rf "$T"`: the copy holds your chats.
- [ ] **Secret `secrets/CF_ACCESS_API_TOKEN`:** create it before `compose up` if the file does not exist (the Cloudflare API token scoped to
  "Access: Service Tokens Write", `docs/cloudflare-access.md` parts 1 and 3). Compose refuses to start the app without the file, which also stops browser use;
  an empty file starts, and sign-in answers `503`. Overwrite it only to rotate the API token (part 6). The secret file of the earlier shared service token is no longer read.
- [ ] **Secret `secrets/PROVIDER_KEY_SECRET`** (only with the model gateway release, MA-128; the compose file of the sync release does not
  reference it): create it only if absent and never overwrite it, because it encrypts stored provider keys. Skip it for a sync-only release.
- [ ] **Settings** `PUBLIC_BASE_URL`, `CF_ACCOUNT_ID` and, once part 4 of the guide has confirmed it, `DEVICE_ACCESS_CLAIM`
  (values and where they go: `docs/cloudflare-access.md` part 3). Check the resolved values: `docker compose -f docker/docker-compose.yml config | grep -E 'PUBLIC_BASE_URL|CF_ACCOUNT_ID|DEVICE_ACCESS'`
  (the secret appears only as a mounted secret, never as a value).
- [ ] The Service Auth policy with "Any Access Service Token" exists on the Access application (`docs/cloudflare-access.md` part 2).

## Deploy

- [ ] Deploy the tag as `docs/release.md` says (build, start). The first start runs the sync migration under one write lock: stop other
  writers (including `backend/auth/cli.py`) first, and expect a longer start on a large database.
- [ ] Startup shows no migration error: `docker compose -f docker/docker-compose.yml logs app | tail -50`. A failed sync step (step 17)
  rolls back only itself and stops the start; earlier committed steps (owner backfill, skills rebuild) stay. If the start keeps failing, restore the backup.

## Smoke test

- [ ] Log in with the browser and open a chat.
- [ ] In the logged-in browser open `/device-signin?name=smoke-test`: the address bar ends at `/device-signin/done#<payload>`; base64url-decode the
  fragment and copy `device.token`, `access.client_id` and `access.client_secret` (a failure here is `#error=signin_not_configured`: a setting or the secret is missing;
  `#error=device_not_added`: Cloudflare did not create the token, see the event `access_token_create_error`). Sign the device out afterwards in Settings.
- [ ] With the two `CF-Access-Client-*` headers (the payload's `access.client_id` and `access.client_secret`, in a header file as in `docs/cloudflare-access.md` part 4) and
  `Authorization: Bearer <device.token>` against `https://<host>`: `GET /api/me` returns the account's user with role `user`;
  `GET /api/sync/pull` returns `200` with `changes` and `next_cursor`; `PUT /api/sync/blobs/<sha256>` answers `201` (`200` on a repeat) and `GET` returns the same bytes. The hash must be the body's sha256:
  `printf smoke > f; H=$(sha256sum f | cut -d' ' -f1)`, then `curl -X PUT --data-binary @f ... https://<host>/api/sync/blobs/$H`.
- [ ] Sign out `smoke-test` in Settings, Signed-in devices; the next request with its token answers `403` with `device_revoked`. The revoked row and the blob stay
  (there is no cleanup route in v1). Check in Cloudflare that its service token `my-ai-device-<device id>` is gone (the app deletes it at sign-out; if not, `docs/cloudflare-access.md` part 6).
- [ ] `docker compose -f docker/docker-compose.yml exec app ip route` shows no default route via `10.250.0.1` (`docs/standards/security.md`).

## Roll back

Decide by the release you go back to. Both start from the stopped app and the whole-`DATA_DIR` backup taken above.

**A. Back to a release without sync** (the previous tag):
1. [ ] Stop the app. Restore the backed-up `DATA_DIR` completely (a backup taken before the upgrade holds no devices or sync tables).
2. [ ] Check out and build that tag; start it.
3. [ ] Phones can no longer sync. Remove the Service Auth rule ("Any Access Service Token") in Cloudflare or leave it: nothing behind it answers sync routes.

**B. Restore onto the sync release** (data damaged, no downgrade):
1. [ ] Before stopping, write down the full device list (Settings, Signed-in devices): each name and whether it is signed out.
2. [ ] Remove the Service Auth rule ("Any Access Service Token") in Cloudflare so no phone reaches the app while you work.
3. [ ] Stop the app, restore the whole `DATA_DIR`, start the same release.
4. [ ] Compare with the restored list: sign out each written-down device that is signed out in your list but active again; sign in again on each phone whose device is missing.
5. [ ] Re-add the Service Auth rule. A phone whose device survived the restore gets `409 cursor_invalid` and resyncs by itself; a phone signed in after the backup gets `401` until it signs in again (`docs/data.md`, Backup and restore).

The SQL statements for undoing the migration in place, and what they cost, are in `docs/data.md`, Sync migration and rollback.
