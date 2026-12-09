import os
import pytest
import tempfile
import shutil
import json
from unittest.mock import patch
from backend.database.init_db import init_db
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.cache_system import cache_system
from backend.database.uuid7 import is_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query

@pytest.fixture(scope="module")
def temp_db():
    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test_chats_artifacts.db")
    with patch("backend.database.db_layer.DB_PATH", db_path), \
         patch("backend.database.init_db.DB_PATH", db_path), \
         patch("backend.database.db_wrapper.DB_PATH", db_path):
        init_db()
        wrapper = DatabaseWrapper()
        yield wrapper
    shutil.rmtree(tmp_dir)

def test_artifact_ops(temp_db):
    db = temp_db
    chat_id = "test_artifacts"
    db.ensure_chat_exists(chat_id, "u1")
    
    file_id = "file_123"
    db.save_file(
        file_id=file_id,
        chat_id=chat_id,
        original_filename="test.txt",
        stored_filename="test_stored.txt",
        mime_type="text/plain",
        file_size=100,
        content_text="file content"
    )
    
    file_meta = db.get_file(file_id)
    assert file_meta is not None
    assert file_meta['original_filename'] == "test.txt"
    
    files = db.get_chat_files(chat_id)
    assert len(files) == 1
    assert files[0]['id'] == file_id
    
    db.delete_file(file_id)
    assert db.get_file(file_id) is None

    # Test update_file_content
    file_id_2 = "file_124"
    db.save_file(
        file_id=file_id_2,
        chat_id=chat_id,
        original_filename="test2.txt",
        stored_filename="test_stored2.txt",
        mime_type="text/plain",
        file_size=100,
        content_text="old content"
    )
    res = db.update_file_content(file_id_2, "new content")
    assert res is True
    file_meta_2 = db.get_file(file_id_2)
    assert file_meta_2['content_text'] == "new content"

    # Test update_file_processing_status
    res = db.update_file_processing_status(file_id_2, "completed")
    assert res is True
    file_meta_2 = db.get_file(file_id_2)
    assert file_meta_2['processing_status'] == "completed"

    # Test flush_sse_chunks fallback path (no chunks)
    res = db.flush_sse_chunks(chat_id, model="test-model")
    assert res is True

    # Test collections
    parent_msg_id = 1
    db.add_collection(chat_id, parent_message_id=parent_msg_id, parent_type="main", collection_type="task_list", items=[])
    cols = db.get_collections(chat_id, parent_message_id=parent_msg_id, parent_type="main")
    assert len(cols) == 1
    assert cols[0]['collection_type'] == "task_list"
    assert cols[0]['items'] == "[]"

def test_flush_sse_chunks_main_detailed(temp_db):
    db = temp_db
    chat_id = "test_flush_main"
    db.ensure_chat_exists(chat_id, "u1")
    
    # 1. Create a parent user message
    msg_parent_id = db.add_message(
        chat_id=chat_id,
        role="user",
        content="Hello, call the tool."
    )
    
    # 2. Add an SSE placeholder to order map
    order_map = [
        {"type": "message", "id": msg_parent_id},
        {"type": "sse", "parent_id": msg_parent_id}
    ]
    db.update_message_order_map(chat_id, order_map)
    
    # 3. Add fragmented SSE chunks to the cache system
    cache_system.initialize_chat(chat_id, overwrite=True)
    
    # Thinking parts
    cache_system.add_sse_chunk(chat_id, msg_parent_id, "main", 0, "thinking", "Thinking part 1. ")
    cache_system.add_sse_chunk(chat_id, msg_parent_id, "main", 1, "thinking", "Thinking part 2.")
    
    # Content parts
    cache_system.add_sse_chunk(chat_id, msg_parent_id, "main", 2, "content", "Here is the response. ")
    cache_system.add_sse_chunk(chat_id, msg_parent_id, "main", 3, "content", "Enjoy!")
    
    # Tool call JSON delta fragments
    delta1 = {"index": 0, "id": "call_abc", "function": {"name": "calculator", "arguments": '{"a": '}}
    delta2 = {"index": 0, "function": {"arguments": '5, "b": 10}'}}
    
    cache_system.add_sse_chunk(chat_id, msg_parent_id, "main", 4, "tool_call", json.dumps(delta1))
    cache_system.add_sse_chunk(chat_id, msg_parent_id, "main", 5, "tool_call", json.dumps(delta2))
    
    # Tool result parts
    cache_system.add_sse_chunk(chat_id, msg_parent_id, "main", 6, "tool_result", "Result is 15")
    
    # 4. Flush SSE chunks to permanent DB
    res = db.flush_sse_chunks(chat_id, model="llama3-model", parent_message_id=msg_parent_id, parent_type="main")
    assert res is True
    
    # 5. Verify database storage & order map updates
    # The cache should be surgically cleaned up
    remaining_chunks = cache_system.get_sse_chunks(chat_id, parent_message_id=msg_parent_id, parent_type="main")
    assert len(remaining_chunks) == 0
    
    # Retrieve messages from DB
    messages = db.get_messages(chat_id)
    # We should have the parent user message, the aggregated assistant message, and the tool result message
    assert len(messages) == 3
    
    # Assistant message
    asst_msg = messages[1]
    assert asst_msg["role"] == "assistant"
    assert asst_msg["content"] == "Here is the response. Enjoy!"
    assert asst_msg["reasoning_content"] == "Thinking part 1. Thinking part 2."
    assert asst_msg["model"] == "llama3-model"
    assert str(asst_msg["parent_id"]) == str(msg_parent_id)
    
    # Verify tool calls were merged correctly
    tool_calls = asst_msg["tool_calls"]
    if isinstance(tool_calls, str):
        tool_calls = json.loads(tool_calls)
    assert len(tool_calls) == 1
    assert tool_calls[0]["id"] == "call_abc"
    assert tool_calls[0]["function"]["name"] == "calculator"
    assert tool_calls[0]["function"]["arguments"] == '{"a": 5, "b": 10}'
    
    # Tool result message
    tool_msg = messages[2]
    assert tool_msg["role"] == "tool"
    assert tool_msg["content"] == "Result is 15"
    assert str(tool_msg["parent_id"]) == str(msg_parent_id)
    
    # Verify order map was updated (replacing 'sse' entry with 'message' entries)
    new_map = db.get_message_order_map(chat_id)
    assert len(new_map) == 3
    assert new_map[0] == {"type": "message", "id": msg_parent_id}
    assert new_map[1] == {"type": "message", "id": asst_msg["id"]}
    assert new_map[2] == {"type": "message", "id": tool_msg["id"]}

def test_flush_sse_chunks_sub_agent(temp_db):
    db = temp_db
    chat_id = "test_flush_sub"
    db.ensure_chat_exists(chat_id, "u1")
    
    # 1. Create a parent message anchoring the sub-agent
    parent_id = db.add_message(
        chat_id=chat_id,
        role="assistant",
        content="Sub-agent is starting..."
    )
    
    # 2. Add SSE chunks for a sub-agent
    cache_system.initialize_chat(chat_id, overwrite=True)
    cache_system.add_sse_chunk(chat_id, parent_id, "sub_agent_x", 0, "thinking", "Sub thinking...")
    cache_system.add_sse_chunk(chat_id, parent_id, "sub_agent_x", 1, "content", "Sub agent content response")
    
    # 3. Flush sub-agent SSE chunks
    res = db.flush_sse_chunks(chat_id, model="sub-model", parent_message_id=parent_id, parent_type="sub_agent_x")
    assert res is True
    
    # 4. Verify sub-agent messages stored
    sub_messages = db.get_all_sub_agent_messages(chat_id)
    assert len(sub_messages) == 1
    sub_msg = sub_messages[0]
    assert sub_msg["role"] == "assistant"
    assert sub_msg["content"] == "Sub agent content response"
    assert sub_msg["reasoning_content"] == "Sub thinking..."
    assert str(sub_msg["parent_message_id"]) == str(parent_id)
    assert sub_msg["parent_type"] == "sub_agent_x"
    assert sub_msg["agent_name"] == "sub_agent_x"
    assert int(sub_msg["sequence_order"]) == 1

# ---------------------------------------------------------------------------
# Sync bookkeeping (MA-119)
# ---------------------------------------------------------------------------


def _flush_one(db, chat_id, **kw):
    parent = db.add_message(chat_id, "user", "go")
    cache_system.initialize_chat(chat_id, overwrite=True)
    cache_system.add_sse_chunk(chat_id, parent, "main", 0, "content", "answer")
    cache_system.add_sse_chunk(chat_id, parent, "main", 1, "tool_result", "tool says")
    return db.flush_sse_chunks(chat_id, model="m", parent_message_id=parent, parent_type="main", **kw)


def test_flushed_assistant_and_tool_rows_get_v7_uuids_and_log_rows_in_insertion_order():
    with migrated_db() as db:
        db.ensure_chat_exists("c", "u1")
        assert _flush_one(db, "c", status="incomplete") is True
        rows = query("SELECT * FROM messages WHERE chat_id = 'c' ORDER BY id")
        assert [r["role"] for r in rows] == ["user", "assistant", "tool"] and all(is_uuid7(r["uuid"]) for r in rows)
        assert [r["status"] for r in rows] == [None, "incomplete", None]
        assert [r["ref"] for r in log_rows("message")] == [r["uuid"] for r in rows]


def test_flush_into_a_tombstoned_chat_writes_nothing():
    with migrated_db() as db:
        db.ensure_chat_exists("c", "u1")
        parent = db.add_message("c", "user", "go")
        cache_system.initialize_chat("c", overwrite=True)
        db.delete_chat("c")  # drops the chunks too: a worker still streaming adds them again
        cache_system.initialize_chat("c", overwrite=True)
        cache_system.add_sse_chunk("c", parent, "main", 0, "content", "late")
        count = len(log_rows())
        assert db.flush_sse_chunks("c", model="m", parent_message_id=parent, parent_type="main") is False
        assert len(log_rows()) == count and query("SELECT * FROM messages WHERE role = 'assistant'") == []


def test_a_failing_log_write_rolls_the_flush_back_and_keeps_the_chunks():
    with migrated_db() as db:
        db.ensure_chat_exists("c", "u1")
        parent = db.add_message("c", "user", "go")
        cache_system.initialize_chat("c", overwrite=True)
        cache_system.add_sse_chunk("c", parent, "main", 0, "content", "answer")
        with patch("backend.database.wrapper.artifact_ops.sync_log.log_messages", side_effect=RuntimeError("boom")):
            assert db.flush_sse_chunks("c", model="m", parent_message_id=parent, parent_type="main") is False
        assert query("SELECT * FROM messages WHERE role = 'assistant'") == []
        assert cache_system.get_sse_chunks("c", parent_message_id=parent, parent_type="main")


def test_save_file_into_a_tombstoned_chat_is_refused():
    with migrated_db() as db:
        db.ensure_chat_exists("c", "u1")
        assert db.save_file("f1", "c", "a.txt", "s.txt", "text/plain", 1) is True
        db.delete_chat("c")  # removes the file row too
        assert db.save_file("f2", "c", "a.txt", "s.txt", "text/plain", 1) is False
        assert query("SELECT * FROM files") == []

BLOCK_A = {"type": "thinking", "thinking": "first", "signature": "sigA=="}
BLOCK_B = {"type": "redacted_thinking", "data": "DATA=="}


def _turn(db, chat_id):
    db.ensure_chat_exists(chat_id, "u1")
    parent = db.add_message(chat_id=chat_id, role="user", content="go")
    db.update_message_order_map(chat_id, [{"type": "message", "id": parent}, {"type": "sse", "parent_id": parent}])
    cache_system.initialize_chat(chat_id, overwrite=True)
    return parent


def test_flush_stores_signed_thinking_blocks_in_order_on_the_assistant_row(temp_db):
    db = temp_db
    parent = _turn(db, "flush_signed_main")
    cache_system.add_sse_chunk("flush_signed_main", parent, "main", 0, "anthropic_thinking", json.dumps([BLOCK_A]))
    cache_system.add_sse_chunk("flush_signed_main", parent, "main", 1, "content", "Answer")
    cache_system.add_sse_chunk("flush_signed_main", parent, "main", 2, "anthropic_thinking", json.dumps([BLOCK_B]))
    assert db.flush_sse_chunks("flush_signed_main", model="m", parent_message_id=parent, parent_type="main") is True
    assistant = db.get_messages("flush_signed_main")[1]
    assert assistant["content"] == "Answer" and assistant["anthropic_thinking"] == [BLOCK_A, BLOCK_B]


def test_flush_writes_null_without_blocks_and_the_user_row_has_none(temp_db):
    db = temp_db
    parent = _turn(db, "flush_signed_none")
    cache_system.add_sse_chunk("flush_signed_none", parent, "main", 0, "content", "Plain")
    assert db.flush_sse_chunks("flush_signed_none", model="m", parent_message_id=parent, parent_type="main") is True
    rows = db.get_messages("flush_signed_none")
    assert rows[1]["anthropic_thinking"] is None and rows[0]["anthropic_thinking"] is None


def test_flush_stores_signed_thinking_blocks_for_a_sub_agent_turn(temp_db):
    db = temp_db
    chat_id = "flush_signed_sub"
    db.ensure_chat_exists(chat_id, "u1")
    parent = db.add_message(chat_id=chat_id, role="assistant", content="starting")
    cache_system.initialize_chat(chat_id, overwrite=True)
    cache_system.add_sse_chunk(chat_id, parent, "agent_x", 0, "anthropic_thinking", json.dumps([BLOCK_A]))
    cache_system.add_sse_chunk(chat_id, parent, "agent_x", 1, "content", "Done")
    assert db.flush_sse_chunks(chat_id, model="m", parent_message_id=parent, parent_type="agent_x") is True
    assert db.get_all_sub_agent_messages(chat_id)[0]["anthropic_thinking"] == [BLOCK_A]
    assert db.get_messages(chat_id, parent_message_id=parent, parent_type="agent_x")[0]["anthropic_thinking"] == [BLOCK_A]


@pytest.mark.parametrize("name,bad", [("text", "not json"), ("dict", json.dumps({"type": "thinking"})), ("elements", json.dumps(["x", 1]))])
def test_flush_with_a_malformed_thinking_chunk_returns_false_and_writes_no_row(temp_db, name, bad):
    db = temp_db
    chat_id = "flush_signed_bad_" + name
    parent = _turn(db, chat_id)
    cache_system.add_sse_chunk(chat_id, parent, "main", 0, "content", "Text")
    cache_system.add_sse_chunk(chat_id, parent, "main", 1, "anthropic_thinking", bad)
    assert db.flush_sse_chunks(chat_id, model="m", parent_message_id=parent, parent_type="main") is False
    assert len(db.get_messages(chat_id)) == 1
