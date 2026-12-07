"""Tests for backend.sync.errors."""
from flask import Flask

from backend.sync.errors import SyncRequestError, sync_error


def test_the_body_has_error_and_code_and_the_status_is_given():
    with Flask(__name__).app_context():
        response, status = sync_error(409, "cursor_invalid", "Pull again.")
        assert status == 409 and response.get_json() == {"error": "Pull again.", "code": "cursor_invalid"}


def test_the_exception_carries_its_parts():
    error = SyncRequestError(400, "invalid_request", "bad")
    assert (error.status, error.code, error.message, str(error)) == (400, "invalid_request", "bad", "bad")
