"""Tests for backend.sync.pull with the database call stubbed: cursor and limit parsing, ordering and the next cursor."""
from unittest.mock import patch

import pytest

from backend import config
from backend.database import sync_log
from backend.database.wrapper.sync_ops import CursorInvalid
from backend.sync import pull
from backend.sync.errors import SyncRequestError

CHAT = dict(uuid="c1", id="c1", rev=1, deleted_at=None, history_rev=1, forked_from=None, fork_point=None, timestamp=1.0, title="T",
            is_custom_title=0, last_model=None, vision_model=None, model_engine=None, max_tokens=1, thinking_budget_tokens=1,
            enable_thinking=1, temperature=1.0, top_p=1.0, top_k=1, min_p=0.1, presence_penalty=0.0, frequency_penalty=0.0)


def message_row(uuid, chat="c1", ord_=1):
    return dict(uuid=uuid, chat_uuid=chat, ord=ord_, rev=1, deleted_at=None, role="user", content="x", reasoning_content=None, model=None,
                tool_calls=None, tool_call_id=None, name=None, parent_uuid=None, attachments=None, duration_ms=None, status=None,
                timestamp=1.0)


def entry(seq, entity, ref, chat_uuid=None, rev=1):
    return dict(seq=seq, entity=entity, ref=ref, chat_uuid=chat_uuid, rev=rev, nonce=f"{seq:016x}")


def stub_page(log, rows=None, chats=None, has_more=False):
    return {"log": log, "has_more": has_more, "rows": rows or {}, "chats": chats or {}, "server_time": 1000}


def run(page, cursor=None, limit=None):
    with patch("backend.sync.pull.db") as db:
        db.get_sync_page.return_value = page
        response = pull.build_pull_response("u1", cursor, limit)
        return response, db.get_sync_page.call_args


def order(response):
    return [(c["entity"], c.get("uuid")) for c in response["changes"]]


def test_chat_objects_come_first_then_the_rest_in_seq_order():
    log = [entry(1, "message", "m1", "c1"), entry(2, "skill", "s1"), entry(3, "chat", "c1"), entry(4, "message", "m2", "c1")]
    rows = {("message", "m1"): message_row("m1"), ("message", "m2"): message_row("m2", ord_=2), ("chat", "c1"): CHAT,
            ("skill", "s1"): dict(uuid="s1", rev=1, deleted_at=None, name="n", description="d", instructions="i", timestamp=1.0)}
    response, _ = run(stub_page(log, rows))
    assert order(response) == [("chat", "c1"), ("message", "m1"), ("skill", "s1"), ("message", "m2")]


def test_a_chat_that_is_not_a_row_of_the_page_is_embedded_once_before_its_messages():
    log = [entry(1, "message", "m1", "c1"), entry(2, "message", "m2", "c1"), entry(3, "message", "m3", "c2")]
    rows = {("message", "m1"): message_row("m1"), ("message", "m2"): message_row("m2", ord_=2), ("message", "m3"): message_row("m3", "c2", 3)}
    chats = {"c1": CHAT, "c2": {**CHAT, "uuid": "c2", "id": "c2"}}
    response, _ = run(stub_page(log, rows, chats))
    assert order(response) == [("chat", "c1"), ("chat", "c2"), ("message", "m1"), ("message", "m2"), ("message", "m3")]


def test_a_chat_row_of_the_page_is_not_embedded_again():
    log = [entry(1, "message", "m1", "c1"), entry(2, "chat", "c1")]
    rows = {("message", "m1"): message_row("m1"), ("chat", "c1"): CHAT}
    response, _ = run(stub_page(log, rows, {}))
    assert order(response).count(("chat", "c1")) == 1


def test_a_stub_for_a_purged_message_adds_no_chat():
    log = [entry(1, "message", "m1", "c1", rev=3)]
    response, _ = run(stub_page(log))
    assert response["changes"] == [{"entity": "message", "uuid": "m1", "chat_uuid": "c1", "deleted_at": 1000, "rev": 4, "purged": True}]


def test_next_cursor_is_the_last_log_row_and_has_more_is_passed_through():
    log = [entry(5, "skill", "s1"), entry(9, "skill", "s2")]
    response, _ = run(stub_page(log, has_more=True))
    assert response["next_cursor"] == sync_log.format_cursor(9, log[1]["nonce"]) and response["has_more"] is True
    assert response["server_time"] == 1000
    assert isinstance(response["next_cursor"], str)


@pytest.mark.parametrize("cursor", [None, "", "0"])
def test_an_empty_page_from_the_start_keeps_the_cursor_zero(cursor):
    response, call = run(stub_page([]), cursor)
    assert response["next_cursor"] == "0" and response["changes"] == []
    assert call.args[1:3] == (0, None)


def test_an_empty_page_echoes_the_request_cursor():
    response, call = run(stub_page([]), "57.9f3a01bc")
    assert response["next_cursor"] == "57.9f3a01bc" and call.args[1:3] == (57, "9f3a01bc")


@pytest.mark.parametrize("cursor", ["abc", "-1", "1.5", "57", "57.", "57.ZZZZZZZZ", "57.9f3a01b", "57.9f3a01bcc", "5" * 19 + ".9f3a01bc",
                                    "².9f3a01bc", "5\n", "57.9f3a01bc\n", "٥٦.9f3a01bc", " 57.9f3a01bc", "57.9F3A01BC"])
def test_a_malformed_cursor_is_invalid_request(cursor):
    with pytest.raises(SyncRequestError) as raised:
        pull.parse_cursor(cursor)
    assert (raised.value.status, raised.value.code) == (400, "invalid_request")


def test_a_cursor_for_row_zero_is_cursor_invalid():
    with pytest.raises(SyncRequestError) as raised:
        pull.parse_cursor("0.9f3a01bc")
    assert (raised.value.status, raised.value.code) == (409, "cursor_invalid")


def test_a_cursor_the_database_refuses_is_cursor_invalid():
    with patch("backend.sync.pull.db") as db:
        db.get_sync_page.side_effect = CursorInvalid()
        with pytest.raises(SyncRequestError) as raised:
            pull.build_pull_response("u1", "5.9f3a01bc", None)
    assert (raised.value.status, raised.value.code) == (409, "cursor_invalid")


def test_limit_default_and_clamp():
    assert pull.parse_limit(None) == config.SYNC_PULL_DEFAULT_LIMIT == 200
    assert pull.parse_limit("5") == 5 and pull.parse_limit("500") == 500
    assert pull.parse_limit("9999") == config.SYNC_PULL_MAX_LIMIT == 500
    assert pull.parse_limit("9" * 5000) == 500
    assert pull.parse_limit("007") == 7


@pytest.mark.parametrize("limit", ["x", "0", "-3", " 5", "+5", "5_0", "5\n", "", "1.5", "٥", "00"])
def test_a_bad_limit_is_invalid_request(limit):
    with pytest.raises(SyncRequestError) as raised:
        pull.parse_limit(limit)
    assert (raised.value.status, raised.value.code) == (400, "invalid_request")


def test_the_page_call_gets_the_parsed_limit_and_the_user():
    _, call = run(stub_page([]), None, "9999")
    assert call.args[0] == "u1" and call.args[3] == 500


def test_a_zero_or_negative_limit_setting_never_makes_an_empty_page():
    with patch("backend.config.SYNC_PULL_MAX_LIMIT", 0), patch("backend.config.SYNC_PULL_DEFAULT_LIMIT", -5):
        assert pull.parse_limit(None) == 1 and pull.parse_limit("50") == 1
    with patch("backend.config.SYNC_PULL_MAX_LIMIT", 10), patch("backend.config.SYNC_PULL_DEFAULT_LIMIT", 200):
        assert pull.parse_limit(None) == 10
