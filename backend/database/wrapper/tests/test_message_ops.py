import os
import pytest
import tempfile
import shutil
import json
from unittest.mock import patch
from backend.database.init_db import init_db
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.sync_log import ChatDeleted, DuplicateMessageUuid
from backend.database.uuid7 import is_uuid7, new_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query, row

@pytest.fixture(scope="module")
def temp_db():
    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test_chats.db")
    with patch("backend.database.db_layer.DB_PATH", db_path), \
         patch("backend.database.init_db.DB_PATH", db_path), \
         patch("backend.database.db_wrapper.DB_PATH", db_path):
        init_db()
        wrapper = DatabaseWrapper()
        yield wrapper
    shutil.rmtree(tmp_dir)

def test_message_ops(temp_db):
    db = temp_db
    chat_id = "test_msg_ops"
    
    db.ensure_chat_exists(chat_id, "u1")
    
    msg_id = db.add_message(
        chat_id=chat_id,
        role="user",
        content="hello database",
        parent_id=None
    )
    assert msg_id is not None
    
    messages = db.get_messages(chat_id)
    assert len(messages) == 1
    assert messages[0]['content'] == "hello database"
    assert messages[0]['id'] == msg_id

    # Test add_tool_result (will add a message with role tool)
    tool_msg_id = db.add_tool_result(
        chat_id=chat_id,
        tool_call_id="call_123",
        name="test_tool",
        content="tool output"
    )
    assert tool_msg_id is not None

    # Test get_last_assistant_message
    db.add_message(
        chat_id=chat_id,
        role="assistant",
        content="hello user"
    )
    last_assistant = db.get_last_assistant_message(chat_id)
    assert last_assistant is not None
    assert last_assistant['content'] == "hello user"

    # Test sub-agent messages
    sub_msg_id = db.add_message(
        chat_id=chat_id,
        role="assistant",
        content="sub agent content",
        parent_id=msg_id,
        parent_type="search"
    )
    sub_messages = db.get_all_sub_agent_messages(chat_id)
    assert len(sub_messages) == 1
    assert sub_messages[0]['content'] == "sub agent content"

    # Test edit_message
    db.edit_message(chat_id, msg_id, "hello edited")
    msgs_after_edit = db.get_messages(chat_id)
    assert msgs_after_edit[0]['content'] == "hello edited"

    # Test delete_sub_agent_message
    db.delete_sub_agent_message(chat_id, sub_msg_id)
    assert len(db.get_all_sub_agent_messages(chat_id)) == 0

    # Test truncate_messages
    # Let's add a bunch of messages and test truncation
    for i in range(5):
        db.add_message(chat_id, role="user", content=f"msg {i}")
    
    msgs_before_trunc = db.get_messages(chat_id)
    assert len(msgs_before_trunc) > 5

    # Truncate to keep the first 2 messages (index up to 2)
    db.truncate_messages(chat_id, 2)
    msgs_after_trunc = db.get_messages(chat_id)
    assert len(msgs_after_trunc) == 2
    # Test rollback_to_last_user_message
    db.add_message(chat_id, role="user", content="user latest")
    db.add_message(chat_id, role="assistant", content="assistant latest")
    res = db.rollback_to_last_user_message(chat_id)
    # delete_message does not return a value, so res is None
    assert res is None or res is True

    # Verify rollback worked
    msgs_after_rollback = db.get_messages(chat_id)
    assert msgs_after_rollback[-1]['role'] == "user"
    rolled_back_msgs = db.get_messages(chat_id)
    assert rolled_back_msgs[-1]['role'] == "user"

    # Test delete_message
    msg_to_delete = rolled_back_msgs[-1]['id']
    db.delete_message(chat_id, msg_to_delete)
    msgs_after_del = db.get_messages(chat_id)
    assert msg_to_delete not in [m['id'] for m in msgs_after_del]

    # Test clear_messages
    db.clear_messages(chat_id)
    assert len(db.get_messages(chat_id)) == 0

def test_message_delete_pointers_cascade(temp_db):
    db = temp_db
    chat_id = "test_msg_pointers"
    db.ensure_chat_exists(chat_id, "u1")
    
    msg1_u = db.add_message(chat_id, "user", "User 1")
    msg2_a = db.add_message(chat_id, "assistant", "Asst 1")
    msg3_u = db.add_message(chat_id, "user", "User 2")
    msg4_a = db.add_message(chat_id, "assistant", "Asst 2")
    
    # 1. Assert initial pointer state
    chat = db.get_chat(chat_id)
    assert chat["last_user_id"] == msg3_u
    assert chat["last_assistant_id"] == msg4_a
    
    # 2. Delete msg4_a (latest assistant message)
    db.delete_message(chat_id, msg4_a)
    
    # 3. Assert pointers rolled back correctly
    chat_after = db.get_chat(chat_id)
    assert chat_after["last_user_id"] == msg3_u
    assert chat_after["last_assistant_id"] == msg2_a
    
    # Assert order map updated to exclude deleted message
    order_map = db.get_message_order_map(chat_id)
    assert not any(e.get('id') == msg4_a for e in order_map if e.get('type') == 'message')

def test_message_delete_history_compression_invalidation(temp_db):
    db = temp_db
    chat_id = "test_msg_compression"
    db.ensure_chat_exists(chat_id, "u1")
    
    msg1 = db.add_message(chat_id, "user", "msg 1")
    msg2 = db.add_message(chat_id, "assistant", "msg 2")
    
    # Set history_compression metadata manually
    comp_data = {"boundary_message_id": msg2, "summary": "Old summary"}
    db.update_chat(chat_id, history_compression=json.dumps(comp_data))
    
    # Assert history_compression set
    chat = db.get_chat(chat_id)
    assert chat["history_compression"] is not None
    
    # Delete message at/before the boundary
    db.delete_message(chat_id, msg2)
    
    # Assert history_compression is now None (invalidated)
    chat_after = db.get_chat(chat_id)
    assert chat_after.get("history_compression") is None


def test_message_attachments_round_trip(temp_db):
    db = temp_db
    db.ensure_chat_exists("attach_chat", "u1")
    refs = [{"file_id": "f1", "name": "a.txt", "size": 3, "mime_type": "text/plain"}]
    with_files = db.add_message("attach_chat", role="user", content="see file", attachments=refs)
    without = db.add_message("attach_chat", role="user", content="no file")
    sub_id = db.add_message("attach_chat", role="assistant", content="sub", parent_id=with_files,
                            parent_type="search", attachments=refs)

    by_id = {m["id"]: m for m in db.get_messages("attach_chat")}
    assert by_id[with_files]["attachments"] == refs
    assert by_id[without]["attachments"] is None
    # Sub-agent rows are unaffected: stored in sub_agent_messages, which has no attachments column
    assert sub_id is not None
    assert [m["content"] for m in db.get_all_sub_agent_messages("attach_chat")] == ["sub"]
    assert all("attachments" not in m for m in db.get_all_sub_agent_messages("attach_chat"))


def test_edit_message_is_scoped_to_chat(temp_db):
    db = temp_db
    for chat in ("edit_scope_a", "edit_scope_b"):
        db.ensure_chat_exists(chat, "u1")
    a_first = db.add_message("edit_scope_a", role="user", content="a first")
    a_reply = db.add_message("edit_scope_a", role="assistant", content="a reply")
    b_first = db.add_message("edit_scope_b", role="user", content="b first")
    b_reply = db.add_message("edit_scope_b", role="assistant", content="b reply")

    # A message id from another chat is refused and nothing changes in either chat
    assert db.edit_message("edit_scope_a", b_first, "hijacked") is False
    assert [m["content"] for m in db.get_messages("edit_scope_b")] == ["b first", "b reply"]
    assert [m["content"] for m in db.get_messages("edit_scope_a")] == ["a first", "a reply"]

    # A missing id is refused too
    assert db.edit_message("edit_scope_a", 999999, "x") is False
    assert [m["content"] for m in db.get_messages("edit_scope_a")] == ["a first", "a reply"]

    # An in-chat edit succeeds and truncates the later history
    assert db.edit_message("edit_scope_a", a_first, "a edited") is True
    assert [m["content"] for m in db.get_messages("edit_scope_a")] == ["a edited"]
    assert a_reply not in [m["id"] for m in db.get_messages("edit_scope_a")]
    assert [m["id"] for m in db.get_messages("edit_scope_b")] == [b_first, b_reply]


def test_get_message_is_scoped_to_the_chat(temp_db):
    db = temp_db
    for chat in ("get_msg_a", "get_msg_b"):
        db.ensure_chat_exists(chat, "u1")
    user_id = db.add_message("get_msg_a", role="user", content="hello")
    reply_id = db.add_message("get_msg_a", role="assistant", content="hi")

    assert db.get_message("get_msg_a", user_id) == {"id": user_id, "role": "user", "content": "hello"}
    assert db.get_message("get_msg_a", reply_id)["role"] == "assistant"
    assert db.get_message("get_msg_b", user_id) is None  # another chat's id
    assert db.get_message("get_msg_a", 999999) is None


def test_duration_ms_is_stored_on_main_and_sub_agent_tool_rows_and_defaults_to_null(temp_db):
    db = temp_db
    chat_id = "test_duration_rows"
    db.ensure_chat_exists(chat_id, "u1")
    anchor = db.add_message(chat_id=chat_id, role="assistant", content="calls")
    timed = db.add_tool_result(chat_id=chat_id, tool_call_id="t1", name="x", content="out", duration_ms=1234)
    untimed = db.add_tool_result(chat_id=chat_id, tool_call_id="t2", name="x", content="out")
    sub = db.add_tool_result(chat_id=chat_id, tool_call_id="t3", name="x", content="out", parent_id=anchor, parent_type="helper", duration_ms=56)
    rows = {m["id"]: m for m in db.get_messages(chat_id)}
    assert rows[timed]["duration_ms"] == 1234 and rows[untimed]["duration_ms"] is None
    sub_rows = db.get_messages(chat_id, parent_message_id=anchor, parent_type="helper")
    assert [m["duration_ms"] for m in sub_rows if m["id"] == sub] == [56]


def test_set_turn_duration_marks_the_last_assistant_row_after_the_message_and_refreshes_the_cache(temp_db):
    db = temp_db
    chat_id = "test_turn_duration"
    db.ensure_chat_exists(chat_id, "u1")
    first_user = db.add_message(chat_id=chat_id, role="user", content="q1")
    first_reply = db.add_message(chat_id=chat_id, role="assistant", content="a1")
    user = db.add_message(chat_id=chat_id, role="user", content="q2")
    mid = db.add_message(chat_id=chat_id, role="assistant", content="calls tool")
    db.add_tool_result(chat_id=chat_id, tool_call_id="t", name="x", content="out")
    last = db.add_message(chat_id=chat_id, role="assistant", content="final")
    assert [m["duration_ms"] for m in db.get_messages(chat_id)] == [None] * 6  # also fills the cache
    assert db.set_turn_duration(chat_id, user, 46000) is True
    rows = {m["id"]: m["duration_ms"] for m in db.get_messages(chat_id)}  # read after the write: cache was invalidated
    assert rows[last] == 46000 and rows[mid] is None and rows[first_reply] is None and rows[first_user] is None


def test_set_turn_duration_does_nothing_when_no_assistant_row_follows(temp_db):
    db = temp_db
    chat_id = "test_turn_duration_none"
    db.ensure_chat_exists(chat_id, "u1")
    user = db.add_message(chat_id=chat_id, role="user", content="q")
    assert db.set_turn_duration(chat_id, user, 10) is False


# ---------------------------------------------------------------------------
# Sync bookkeeping (MA-119): uuids, change log, tombstones
# ---------------------------------------------------------------------------


@pytest.fixture
def sdb():
    with migrated_db() as wrapper:
        wrapper.ensure_chat_exists("c1", "u1")
        yield wrapper


def _live(chat_id="c1"):
    return [m["content"] for m in query("SELECT content FROM messages WHERE chat_id = ? AND deleted_at IS NULL ORDER BY id", (chat_id,))]


def _three(db):
    return [db.add_message("c1", role, text) for role, text in (("user", "u1"), ("assistant", "a1"), ("user", "u2"))]


def test_server_made_message_has_a_v7_uuid_rev_1_and_one_log_row(sdb):
    mid = sdb.add_message("c1", "user", "hi")
    message = row("messages", mid)
    assert is_uuid7(message["uuid"]) and message["rev"] == 1
    assert [(r["rev"], r["chat_uuid"]) for r in log_rows("message", message["uuid"])] == [(1, row("chats", "c1")["uuid"])]


def test_a_supplied_uuid_is_stored_and_a_repeat_raises_and_writes_nothing(sdb):
    given = new_uuid7()
    mid = sdb.add_message("c1", "user", "hi", uuid=given)
    assert row("messages", mid)["uuid"] == given
    with pytest.raises(DuplicateMessageUuid):
        sdb.add_message("c1", "user", "again", uuid=given)
    assert _live() == ["hi"] and len(log_rows("message")) == 1


def test_message_uuid_exists_sees_live_and_tombstoned_rows(sdb):
    given = new_uuid7()
    sdb.add_message("c1", "user", "hi", uuid=given)
    assert sdb.message_uuid_exists(given) is True and sdb.message_uuid_exists(new_uuid7()) is False
    sdb.clear_messages("c1")
    assert sdb.message_uuid_exists(given) is True


def test_status_is_stored_when_given(sdb):
    mid = sdb.add_message("c1", "assistant", "partial", status="incomplete")
    assert row("messages", mid)["status"] == "incomplete"
    assert row("messages", sdb.add_message("c1", "assistant", "done"))["status"] is None


def test_an_append_leaves_the_chat_rev_and_history_rev_alone(sdb):
    before = row("chats", "c1")
    sdb.add_message("c1", "user", "hi")
    after = row("chats", "c1")
    assert (after["rev"], after["history_rev"]) == (before["rev"], before["history_rev"])


def test_a_temporary_chats_messages_get_a_uuid_but_no_log_row(sdb):
    sdb.ensure_chat_exists("t1", "u1")
    sdb.mark_chat_temporary("t1")
    mid = sdb.add_message("t1", "user", "hi")
    assert is_uuid7(row("messages", mid)["uuid"]) and log_rows("message") == []


def test_an_insert_into_a_tombstoned_chat_writes_nothing(sdb):
    sdb.delete_chat("c1")
    with pytest.raises(ChatDeleted):
        sdb.add_message("c1", "user", "late")
    assert query("SELECT * FROM messages WHERE content = 'late'") == []


def test_sub_agent_rows_are_untouched(sdb):
    mid = sdb.add_message("c1", "user", "q")
    sdb.add_message("c1", "assistant", "sub", parent_id=mid, parent_type="search_web_agent")
    assert len(query("SELECT * FROM sub_agent_messages")) == 1 and len(log_rows("message")) == 1


def test_reads_skip_a_tombstoned_row(sdb):
    first, second, _ = _three(sdb)
    sdb.delete_message("c1", second)
    assert [m["id"] for m in sdb.get_messages("c1")] == [first]
    assert sdb.get_message("c1", second) is None
    assert sdb.get_last_assistant_message("c1") is None


def test_set_turn_duration_bumps_rev_and_logs(sdb):
    user, assistant, _ = _three(sdb)
    assert sdb.set_turn_duration("c1", user, 1234) is True
    message = row("messages", assistant)
    assert (message["duration_ms"], message["rev"]) == (1234, 2)
    assert [r["rev"] for r in log_rows("message", message["uuid"])] == [1, 2]
    assert sdb.set_turn_duration("c1", 10_000, 1) is False


def test_edit_keeps_the_message_live_bumps_its_rev_and_tombstones_the_tail_with_one_history_bump(sdb):
    first, second, third = _three(sdb)
    chat = row("chats", "c1")
    assert sdb.edit_message("c1", first, "edited") is True
    assert _live() == ["edited"]
    edited = row("messages", first)
    assert edited["rev"] == 2 and edited["deleted_at"] is None
    assert [row("messages", i)["deleted_at"] is not None for i in (second, third)] == [True, True]
    after = row("chats", "c1")
    assert (after["history_rev"], after["rev"]) == (chat["history_rev"] + 1, chat["rev"] + 1)
    assert [r["rev"] for r in log_rows("message", edited["uuid"])] == [1, 2]
    assert [r["rev"] for r in log_rows("message", row("messages", second)["uuid"])] == [1, 2]
    assert [r["rev"] for r in log_rows("chat", chat["uuid"])][-1] == after["rev"]


def test_editing_the_last_message_has_no_tombstones_but_still_bumps_history_rev(sdb):
    *_, last = _three(sdb)
    history = row("chats", "c1")["history_rev"]
    assert sdb.edit_message("c1", last, "new") is True
    assert _live() == ["u1", "a1", "new"]
    assert row("chats", "c1")["history_rev"] == history + 1


def test_edit_of_a_missing_tombstoned_or_foreign_message_changes_nothing(sdb):
    first, second, _ = _three(sdb)
    sdb.delete_message("c1", second)
    count, chat = len(log_rows()), row("chats", "c1")
    assert sdb.edit_message("c1", second, "x") is False
    assert sdb.edit_message("c1", 99_999, "x") is False
    assert (len(log_rows()), row("chats", "c1")["rev"]) == (count, chat["rev"])


def test_delete_from_a_middle_message_tombstones_it_and_the_rest_once(sdb):
    first, second, third = _three(sdb)
    chat = row("chats", "c1")
    sdb.delete_message("c1", second)
    assert _live() == ["u1"]
    assert row("chats", "c1")["history_rev"] == chat["history_rev"] + 1
    assert sdb.get_message_order_map("c1") == [{"type": "message", "id": first}]
    count = len(log_rows())
    sdb.delete_message("c1", second)  # a second delete of the same tail changes nothing
    assert len(log_rows()) == count and row("chats", "c1")["history_rev"] == chat["history_rev"] + 1


def test_stop_with_a_tail_tombstones_it_and_without_a_tail_bumps_nothing(sdb):
    sdb.add_message("c1", "user", "u1")
    sdb.add_message("c1", "assistant", "a1")
    chat = row("chats", "c1")
    sdb.rollback_to_last_user_message("c1")  # the assistant row follows the last user message
    assert _live() == ["u1"]
    after = row("chats", "c1")
    assert after["history_rev"] == chat["history_rev"] + 1
    count = len(log_rows())
    sdb.rollback_to_last_user_message("c1")  # nothing after the last user message now
    assert len(log_rows()) == count and row("chats", "c1")["history_rev"] == after["history_rev"]


def test_clear_messages_tombstones_everything_with_one_bump_and_empty_chat_bumps_nothing(sdb):
    _three(sdb)
    history = row("chats", "c1")["history_rev"]
    sdb.clear_messages("c1")
    assert _live() == [] and row("chats", "c1")["history_rev"] == history + 1
    sdb.clear_messages("c1")
    assert row("chats", "c1")["history_rev"] == history + 1


def test_truncate_past_the_end_writes_nothing(sdb):
    _three(sdb)
    count = len(log_rows())
    assert sdb.truncate_messages("c1", 50) is True
    assert len(log_rows()) == count


def test_sub_agent_rows_of_tombstoned_messages_are_gone(sdb):
    first, second, _ = _three(sdb)
    sdb.add_message("c1", "assistant", "sub", parent_id=second, parent_type="search_web_agent")
    sdb.delete_message("c1", second)
    assert query("SELECT * FROM sub_agent_messages") == []


def test_a_failure_after_the_tombstone_update_rolls_rows_and_log_back_together(sdb):
    _three(sdb)
    count, history = len(log_rows()), row("chats", "c1")["history_rev"]
    with patch("backend.database.wrapper.message_ops.sync_log.bump_history", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            sdb.clear_messages("c1")
    assert _live() == ["u1", "a1", "u2"] and len(log_rows()) == count
    assert row("chats", "c1")["history_rev"] == history


def test_a_tombstoned_chat_refuses_edit_delete_and_clear(sdb):
    first, *_ = _three(sdb)
    sdb.delete_chat("c1")
    count = len(log_rows())
    assert sdb.edit_message("c1", first, "x") is False
    sdb.delete_message("c1", first)
    sdb.clear_messages("c1")
    assert len(log_rows()) == count
def test_get_messages_parses_anthropic_thinking_and_keeps_a_non_json_string(temp_db):
    db = temp_db
    chat_id = "parse_signed"
    db.ensure_chat_exists(chat_id, "u1")
    from backend.database.db_layer import make_connection
    conn = make_connection()
    try:
        blocks = [{"type": "thinking", "thinking": "t", "signature": "s"}]
        conn.execute("INSERT INTO messages (chat_id, role, content, anthropic_thinking) VALUES (?, 'assistant', 'a', ?)", (chat_id, json.dumps(blocks)))
        conn.execute("INSERT INTO messages (chat_id, role, content, anthropic_thinking) VALUES (?, 'assistant', 'b', 'garbled')", (chat_id,))
        conn.execute("INSERT INTO messages (chat_id, role, content) VALUES (?, 'user', 'c')", (chat_id,))
        conn.commit()
    finally:
        conn.close()
    from backend.database.cache_layer import cache_layer
    cache_layer.invalidate("messages", f"chat:{chat_id}")
    rows = db.get_messages(chat_id)
    assert rows[0]["anthropic_thinking"] == blocks and rows[1]["anthropic_thinking"] == "garbled" and rows[2]["anthropic_thinking"] is None
