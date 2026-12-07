"""Sync routes (`/api/sync`, `docs/sync.md`). Every request runs behind `authenticate_request`, so `g.user` is a browser session or a paired device."""
from flask import Blueprint, g, jsonify, request

from backend.logging import error_detail, log_event
from backend.sync.errors import SyncRequestError, sync_error
from backend.sync.pull import build_pull_response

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
