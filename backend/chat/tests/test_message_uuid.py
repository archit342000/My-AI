"""Tests for backend.chat.message_uuid: reading the client-made uuid of the turn's user message."""
import json

import pytest
from flask import Flask

from backend.chat.message_uuid import duplicate_message_response, invalid_uuid_response, read_client_uuid
from backend.database.uuid7 import new_uuid7


@pytest.fixture
def app():
    return Flask(__name__)


def test_a_valid_v7_uuid_is_returned():
    given = new_uuid7()
    assert read_client_uuid({"role": "user", "content": "x", "uuid": given}) == (given, None)


@pytest.mark.parametrize("message", [None, "text", [], 5, {"role": "user", "content": "x"}])
def test_an_absent_uuid_or_a_non_object_message_is_none_without_an_error(message):
    assert read_client_uuid(message) == (None, None)


@pytest.mark.parametrize("bad", ["not-a-uuid", "", None, 7, new_uuid7().upper(), "00000000-0000-4000-8000-000000000000"])
def test_a_present_but_invalid_uuid_gives_a_400_invalid_uuid_response(bad, app):
    with app.app_context():
        value, response = read_client_uuid({"uuid": bad})
    assert value is None and response.status_code == 400
    assert json.loads(response.get_data()) == {"error": "uuid must be a lowercase UUIDv7", "code": "invalid_uuid"}


def test_the_response_helpers_carry_error_and_code(app):
    with app.app_context():
        assert (invalid_uuid_response().status_code, duplicate_message_response().status_code) == (400, 409)
        assert json.loads(duplicate_message_response().get_data())["code"] == "duplicate_message"
