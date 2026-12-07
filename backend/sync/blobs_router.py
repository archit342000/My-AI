"""Attachment blob routes (`/api/sync/blobs`): owner-scoped upload and download by sha256 (`docs/sync-device.md`).

Kept apart from the sync router so the sync stories that share that file do not conflict with it. Blobs are opaque
bytes: the server never parses, indexes or renders them, and serves them only as forced downloads.
"""
import sqlite3

from flask import Blueprint, jsonify, request, send_file
from werkzeug.exceptions import RequestEntityTooLarge

from backend import config
from backend.auth.context import current_user_id
from backend.logging import error_detail, log_event
from backend.sync import blobs

blobs_bp = Blueprint("blobs", __name__)


def _error(message: str, code: str, status: int):
    return jsonify({"error": message, "code": code}), status


def _not_found():
    return _error("Not found", "not_found", 404)


def _too_large():
    return _error("Attachment is too large. Choose a smaller file.", "payload_too_large", 413)


@blobs_bp.route("/<sha256>", methods=["PUT"])
def put_blob(sha256):
    """Store the raw request body under its sha256 for the caller; 201 the first time, 200 when already stored."""
    user_id = current_user_id()
    if not user_id:
        return jsonify({"error": "Forbidden"}), 403
    if not blobs.is_sha256(sha256):
        return _error("The hash must be 64 lowercase hex characters", "invalid_request", 400)
    if request.content_length is not None and request.content_length > config.SYNC_BLOB_MAX_BYTES:
        return _too_large()
    try:
        stored_sha, size, created = blobs.store_blob(user_id, request.stream, sha256, request.content_type)
    except blobs.HashMismatch:
        return _error("The body does not match the hash", "hash_mismatch", 400)
    except (blobs.BlobTooLarge, RequestEntityTooLarge):
        return _too_large()
    except (OSError, sqlite3.Error) as e:
        log_event("sync_blob_error", {"sha256": sha256, "error": error_detail(e)})
        return _error("Could not store the attachment. Try again.", "server_error", 500)
    return jsonify({"sha256": stored_sha, "size": size}), 201 if created else 200


@blobs_bp.route("/<sha256>", methods=["GET", "HEAD"])
def get_blob(sha256):
    """Return the caller's blob as a forced download; an unknown, malformed or another user's hash is 404."""
    user_id = current_user_id()
    if not user_id:
        return jsonify({"error": "Forbidden"}), 403
    row = blobs.get_attachment_blob(user_id, sha256)
    if row is None:
        return _not_found()
    try:
        handle = open(blobs.blob_path(user_id, sha256), "rb")
    except FileNotFoundError:
        log_event("sync_blob_missing_error", {"sha256": sha256})
        return _not_found()
    except OSError as e:
        log_event("sync_blob_error", {"sha256": sha256, "error": error_detail(e)})
        return _error("Could not read the attachment. Try again.", "server_error", 500)
    response = send_file(handle, mimetype=row["mime_type"] or blobs.DEFAULT_MIME, as_attachment=True,
                         download_name=sha256, etag=False, conditional=False)
    response.headers["Content-Length"] = str(row["size"])
    response.headers["ETag"] = f'"{sha256}"'
    response.headers["Cache-Control"] = "private"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "sandbox"
    return response
