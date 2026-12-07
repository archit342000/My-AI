"""The client-made `uuid` of the user message that starts a turn (`docs/sync.md`, "Ids" and the `409 duplicate_message` row)."""
from typing import Any, Optional

from flask import Response, jsonify

from backend.database.uuid7 import is_uuid7


def invalid_uuid_response() -> Response:
    """The `400 invalid_uuid` response (body: `error` and the machine `code` of `docs/sync.md`, "Errors")."""
    response = jsonify({"error": "uuid must be a lowercase UUIDv7", "code": "invalid_uuid"})
    response.status_code = 400
    return response


def duplicate_message_response() -> Response:
    """The `409 duplicate_message` response: a message with this uuid already exists, so nothing is written."""
    response = jsonify({"error": "a message with this uuid already exists", "code": "duplicate_message"})
    response.status_code = 409
    return response


def read_client_uuid(user_message: Any) -> tuple[Optional[str], Optional[Response]]:
    """
    Read the optional `uuid` of the last element of `messages`.

    Args:
        user_message: The last element of the request's `messages` (any JSON value).

    Returns:
        `(uuid, None)` with the validated uuid, or `(None, None)` when the field is absent (the server makes one), or
        `(None, response)` with a ready `400 invalid_uuid` response when it is present but not a lowercase UUIDv7.
    """
    if not isinstance(user_message, dict) or "uuid" not in user_message:
        return None, None
    value = user_message["uuid"]
    if not is_uuid7(value):
        return None, invalid_uuid_response()
    return value, None
