"""
Per-user settings and MCP server definitions (`/api/user`, `docs/user-data.md`). Runs behind `authenticate_request`, so a browser
session and a signed-in device both reach it as their user; a device's id is recorded on the change-log rows.

Thin routes: bodies are read with `read_json_object`, checked by the shared pure validators (the rules the push appliers use), written
by the database mixins and answered through `public_setting` / `public_mcp`, so nothing a row holds that breaks the credential rules is
shown. No `Content-Length` over twice the setting value limit is read.
"""
from typing import Any, Tuple

from flask import Blueprint, g, jsonify, request
from werkzeug.exceptions import HTTPException

from backend import config
from backend.database import db
from backend.logging import error_detail, log_event
from backend.user_data import validators
from backend.user_data.public import public_mcp, public_setting
from backend.utils import read_json_object

user_data_bp = Blueprint("user_data", __name__)

_MESSAGES = {
    validators.CREDENTIAL: "Credentials cannot be stored here.",
    validators.INVALID: "That value is not valid.",
    validators.UNKNOWN: "That value is not valid.",
    validators.TOO_LARGE: "That value is too large.",
    validators.LIMIT: "Too many items. Remove one first.",
}


def _error(status: int, message: str) -> Tuple[Any, int]:
    return jsonify({"error": message}), status


def _refused(e: validators.UserDataError) -> Tuple[Any, int]:
    """The fixed `400` of a rule violation; the exception text is never shown."""
    return _error(400, _MESSAGES.get(e.reason, _MESSAGES[validators.INVALID]))


def _device_id() -> Any:
    device = getattr(g, "device", None)
    return device["id"] if device else None


@user_data_bp.before_request
def _limit_body() -> Any:
    """`413` for a body over twice `USER_SETTING_VALUE_MAX_BYTES`, by `Content-Length` or, for a chunked body, by what was read."""
    limit = 2 * config.USER_SETTING_VALUE_MAX_BYTES
    if request.method in ("POST", "PUT", "PATCH") and (
            (request.content_length or 0) > limit or len(request.get_data(cache=True)) > limit):
        return _error(413, "That request is too large.")
    return None


@user_data_bp.errorhandler(Exception)
def _unexpected(e: Exception) -> Any:
    if isinstance(e, HTTPException):
        return e
    log_event("user_data_error", {"error": error_detail(e)})
    return _error(500, "Could not save that. Try again.")


@user_data_bp.route("/settings", methods=["GET"])
def list_settings() -> Any:
    """`{"settings": {key: value}}` of the caller's live settings; one that reads as blank (poisoned storage) is left out."""
    out = {}
    for key, text in db.get_user_settings(g.user["id"]).items():
        clean, value = public_setting(key, text)
        if clean:
            out[key] = value
    return jsonify({"settings": out})


@user_data_bp.route("/settings/<key>", methods=["PUT"])
def put_setting(key: str) -> Any:
    """Set a setting (body `{"value": ...}`); a deleted key is brought back. Returns `{"key", "value"}`."""
    data, err = read_json_object()
    if err:
        return err
    if set(data) != {"value"}:
        return _error(400, _MESSAGES[validators.INVALID])
    try:
        db.set_user_setting(g.user["id"], key, data["value"], _device_id())
    except validators.UserDataError as e:
        return _refused(e)
    return jsonify({"key": key, "value": data["value"]})


@user_data_bp.route("/settings/<key>", methods=["DELETE"])
def delete_setting(key: str) -> Any:
    """Delete a setting; `404` when the caller has no live setting with this key."""
    if not db.delete_user_setting(g.user["id"], key, _device_id()):
        return _error(404, "Setting not found.")
    return jsonify({"success": True})


@user_data_bp.route("/mcp-servers", methods=["GET"])
def list_mcp_servers() -> Any:
    """`{"servers": [...]}`: the caller's live definitions, each with `uuid`, `name`, `url`, `command`, `args`, `enabled`."""
    return jsonify({"servers": [public_mcp(row) for row in db.list_mcp_servers(g.user["id"])]})


@user_data_bp.route("/mcp-servers", methods=["POST"])
def create_mcp_server() -> Any:
    """Create a definition (`name` and `url` or `command`; `args`, `enabled` optional); the server makes its uuid."""
    data, err = read_json_object()
    if err:
        return err
    try:
        row = db.create_mcp_server(g.user["id"], data, _device_id())
    except validators.UserDataError as e:
        return _refused(e)
    return jsonify(public_mcp(row))


@user_data_bp.route("/mcp-servers/<uuid>", methods=["PATCH"])
def update_mcp_server(uuid: str) -> Any:
    """Change some fields of a definition; `404` for an unknown, deleted or another user's uuid."""
    data, err = read_json_object()
    if err:
        return err
    try:
        row = db.update_mcp_server(g.user["id"], uuid, data, _device_id())
    except validators.UserDataError as e:
        return _refused(e)
    if row is None:
        return _error(404, "Server not found.")
    return jsonify(public_mcp(row))


@user_data_bp.route("/mcp-servers/<uuid>", methods=["DELETE"])
def delete_mcp_server(uuid: str) -> Any:
    """Delete a definition; `404` when the caller has no live definition with this uuid."""
    if not db.delete_mcp_server(g.user["id"], uuid, _device_id()):
        return _error(404, "Server not found.")
    return jsonify({"success": True})
