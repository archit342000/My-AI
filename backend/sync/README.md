# backend/sync
**Role:** Server side of the device sync API (`docs/sync.md`, `docs/sync-device.md`). This directory holds the attachment blob store and its routes; pull, push and forking are added by their own stories.

## 📄 Core Files
| File | Purpose | Key Symbols/Exports |
| :--- | :--- | :--- |
| `__init__.py` | Package marker. | |
| `blobs.py` | Content-addressed attachment storage per owner (`BLOB_STORAGE_PATH/<user_id>/<sha[0:2]>/<sha>`). `store_blob` is the only writer: it streams, hashes and bounds the body (`SYNC_BLOB_MAX_BYTES`), replaces atomically and reports whether the owner's row was new. | `store_blob`, `blob_path`, `is_sha256`, `normalise_mime`, `get_attachment_blob`, `BlobTooLarge`, `HashMismatch` |
| `blobs_router.py` | `PUT`, `GET` and `HEAD /api/sync/blobs/<sha256>`. Owner-scoped: an unknown, malformed or another user's hash is `404` with one body; no role bypass. Downloads are forced (`attachment`, `nosniff`, sandbox CSP). | `blobs_bp` |

## 🧩 Architectural Context
*   **Dependencies:** `backend.database` (`attachment_blobs` table via `BlobOpsMixin`), `backend.auth.context` (owner), `backend.config` (`BLOB_STORAGE_PATH`, `SYNC_BLOB_MAX_BYTES`), `backend.logging`.
*   **Used by:** `backend/files/blob_link.py` links web-uploaded files to blobs at send time.
*   **Conventions:** blobs are never shared across users (a global dedupe would be an existence oracle). Blobs are not deleted with messages and there is no quota yet. The blueprint is registered in `app.py`.
*   **Testing:** `EMBEDDING_URL=http://mock AI_URL=http://mock AI_API_KEY=dummy PYTHONPATH=. python -m pytest backend/sync`
