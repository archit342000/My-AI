"""Sync routes (`/api/sync`, `docs/sync.md`). Every request runs behind `authenticate_request`, so `g.user` is a browser session or a signed-in device."""
from typing import Any

from flask import Blueprint, g, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from backend import config
from backend.logging import error_detail, log_event
from backend.sync.errors import SyncRequestError, payload_too_large, sync_error
from backend.sync.pull import build_pull_response
from backend.sync.push import handle_push
from backend.utils import read_json_object

sync_bp = Blueprint("sync", __name__)


@sync_bp.route("/pull", methods=["GET"])
def pull():
    """One page of the caller's changes after `cursor`, tombstones included (`limit` log rows, default 200, max 500)."""
    try:
        return jsonify(build_pull_response(g.user["id"], request.args.get("cursor"), request.args.get("limit")))
    except SyncRequestError as e:
        return sync_error(e.status, e.code, e.message)
    except Exception as e:
        log_event("sync_pull_error", {"error": error_detail(e)})
        return sync_error(500, "server_error", "Could not load changes. Try again.")


@sync_bp.route("/push", methods=["POST"])
def push() -> Any:
    """Apply the device's outbox (`docs/sync.md`, "Push"); a replay of the same `push_id` returns the stored response."""
    try:
        if request.content_length is not None and request.content_length > config.SYNC_PUSH_MAX_BODY_BYTES:
            raise payload_too_large()
        if len(request.get_data(cache=True)) > config.SYNC_PUSH_MAX_BODY_BYTES:  # a chunked body has no Content-Length
            raise payload_too_large()
        body, err = read_json_object(extra={"code": "invalid_request"})
        if err:
            return err
        device = getattr(g, "device", None)
        response, replayed = handle_push(g.user["id"], device["id"] if device else None, body)
        reply = jsonify(response)
        if replayed:
            reply.headers["Idempotent-Replay"] = "true"
        return reply
    except RequestEntityTooLarge:
        e = payload_too_large()
        return sync_error(e.status, e.code, e.message)
    except SyncRequestError as e:
        return sync_error(e.status, e.code, e.message)
    except Exception as e:
        log_event("sync_push_error", {"error": error_detail(e)})
        return sync_error(500, "server_error", "Could not apply the push. Try again.")
