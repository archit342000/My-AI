"""Tests for `SyncOpsMixin.get_sync_page`: the one-snapshot read behind sync pull."""
import pytest

from backend.database import sync_log
from backend.database.db_layer import make_connection
from backend.database.wrapper import sync_ops
from backend.database.wrapper.sync_ops import CursorInvalid
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, row
from backend.database.wrapper.tests.sync_pull_helpers import log, page, put_mcp, put_setting, write
from backend.sync import wire


@pytest.fixture
def db():
    with migrated_db() as wrapper:
        yield wrapper


def chat_uuid(chat_id):
    return row("chats", chat_id)["uuid"]


def refs(result):
    return [(e["entity"], e["ref"]) for e in result["log"]]


def test_a_page_from_the_start_holds_the_current_state_of_every_entity_with_tombstones(db):
    db.ensure_chat_exists("c1", "u1")
    db.add_message("c1", "user", "hi")
    db.add_skill("s1", "skill", "d", "i", "u1")
    db.add_skill("s2", "gone", "d", "i", "u1")
    db.delete_skill("s2", "u1")
    db.create_persona("p", "content", "u1")
    db.add_preference("likes tea", "food", "u1")
    put_setting("u1", "theme", "dark")
    mcp = put_mcp("u1")
    result = page(db, "u1")
    entities = {entity for entity, _ in refs(result)}
    assert entities == {"chat", "message", "skill", "persona", "memory", "setting", "mcp_server"}
    assert result["has_more"] is False
    assert result["rows"][("skill", row("skills", "s2")["uuid"])]["deleted_at"] is not None
    assert result["rows"][("setting", "theme")]["value"] == '"dark"'
    assert result["rows"][("mcp_server", mcp)]["args"] == '["--flag"]'
    assert isinstance(result["server_time"], int)


def test_messages_carry_the_chat_uuid_ord_and_parent_uuid(db):
    db.ensure_chat_exists("c1", "u1")
    db.add_message("c1", "user", "q")
    first_message_id = row("messages", 1)["id"]
    db.add_message("c1", "assistant", "a", parent_id=first_message_id)
    result = page(db, "u1")
    messages = [r for (entity, _), r in result["rows"].items() if entity == "message"]
    by_ord = {m["ord"]: m for m in messages}
    assert set(by_ord) == {1, 2}
    assert by_ord[2]["chat_uuid"] == chat_uuid("c1")
    assert by_ord[2]["parent_uuid"] == by_ord[1]["uuid"]
    assert by_ord[1]["parent_uuid"] is None


def test_only_the_columns_asked_for_are_read(db):
    db.ensure_chat_exists("c1", "u1")
    db.add_message("c1", "user", "q")
    result = page(db, "u1")
    chat = result["rows"][("chat", chat_uuid("c1"))]
    assert set(chat) == set(wire.SELECT_COLUMNS["chat"])
    assert not {"message_order_map", "history_compression", "persona_snapshot", "user_id", "field_ts"} & set(chat)
    message = next(r for (entity, _), r in result["rows"].items() if entity == "message")
    assert set(message) == set(wire.SELECT_COLUMNS["message"]) | {"chat_uuid", "ord", "parent_uuid"}
    mcp = put_mcp("u1")
    assert "field_ts" not in page(db, "u1")["rows"][("mcp_server", mcp)]


def test_rows_after_the_cursor_only(db):
    db.add_skill("s1", "one", "d", "i", "u1")
    first = page(db, "u1")
    last = first["log"][-1]
    db.add_skill("s2", "two", "d", "i", "u1")
    after = page(db, "u1", last["seq"], sync_log.cursor_check(last["seq"], last["nonce"]))
    assert refs(after) == [("skill", row("skills", "s2")["uuid"])]


def test_only_the_newest_log_row_of_an_entity_and_ref_is_returned(db):
    db.add_skill("s1", "one", "d", "i", "u1")
    db.add_skill("s1", "renamed", "d", "i", "u1")
    db.add_skill("s1", "again", "d", "i", "u1")
    result = page(db, "u1")
    assert len(result["log"]) == 1 and result["log"][0]["rev"] == 3
    assert result["rows"][("skill", row("skills", "s1")["uuid"])]["name"] == "again"


def test_a_row_superseded_after_page_one_is_absent_from_it_and_delivered_once_later(db):
    db.add_skill("s1", "one", "d", "i", "u1")
    db.add_skill("s2", "two", "d", "i", "u1")
    db.add_skill("s3", "three", "d", "i", "u1")
    db.add_skill("s1", "one edited", "d", "i", "u1")
    first = page(db, "u1", limit=2)
    assert [r["ref"] for r in first["log"]] == [row("skills", "s2")["uuid"], row("skills", "s3")["uuid"]]
    assert first["has_more"] is True
    last = first["log"][-1]
    second = page(db, "u1", last["seq"], sync_log.cursor_check(last["seq"], last["nonce"]), limit=2)
    assert refs(second) == [("skill", row("skills", "s1")["uuid"])] and second["log"][0]["rev"] == 2
    assert second["has_more"] is False


def test_limit_and_has_more_use_the_extra_row_only_as_a_flag(db):
    for n in range(3):
        db.add_skill(f"s{n}", f"n{n}", "d", "i", "u1")
    assert (len(page(db, "u1", limit=3)["log"]), page(db, "u1", limit=3)["has_more"]) == (3, False)
    two = page(db, "u1", limit=2)
    assert (len(two["log"]), two["has_more"]) == (2, True)


def test_a_live_temporary_chat_and_its_messages_are_left_out_and_the_page_stays_full(db):
    db.ensure_chat_exists("t1", "u1")
    db.mark_chat_temporary("t1")
    db.add_message("t1", "user", "secret")
    for n in range(3):
        db.add_skill(f"s{n}", f"n{n}", "d", "i", "u1")
    # a message log row of the temporary chat (as if logged before the chat was marked)
    log("u1", "message", "m-temp", 1, chat_uuid=chat_uuid("t1"))
    result = page(db, "u1", limit=2)
    assert [e["entity"] for e in result["log"]] == ["skill", "skill"] and result["has_more"] is True
    everything = page(db, "u1")
    assert [e["entity"] for e in everything["log"]] == ["skill"] * 3


def test_a_saved_temporary_chat_and_its_messages_are_returned(db):
    db.ensure_chat_exists("t1", "u1")
    db.mark_chat_temporary("t1")
    db.add_message("t1", "user", "kept")
    db.update_chat("t1", is_temporary=0)
    result = page(db, "u1")
    assert {e["entity"] for e in result["log"]} == {"chat", "message"}
    assert result["rows"][("chat", chat_uuid("t1"))]["rev"] >= 2


def test_a_tombstoned_temporary_chat_is_returned(db):
    db.ensure_chat_exists("t1", "u1")
    db.mark_chat_temporary("t1")
    db.delete_chat("t1")
    result = page(db, "u1")
    assert refs(result) == [("chat", chat_uuid("t1"))]
    assert result["rows"][("chat", chat_uuid("t1"))]["deleted_at"] is not None


def test_a_log_row_whose_entity_row_is_gone_comes_back_without_state(db):
    db.add_skill("s1", "one", "d", "i", "u1")
    uid = row("skills", "s1")["uuid"]
    write("DELETE FROM skills WHERE id = 's1'")
    result = page(db, "u1")
    assert refs(result) == [("skill", uid)] and ("skill", uid) not in result["rows"]


def test_another_users_rows_never_appear_and_a_forged_log_row_yields_no_state(db):
    db.add_skill("s1", "mine", "d", "i", "u1")
    db.add_skill("sb", "secret skill", "d", "i", "u2")
    db.ensure_chat_exists("cb", "u2")
    db.add_message("cb", "user", "bob's secret")
    put_setting("u2", "k", "v")
    victim = row("skills", "sb")["uuid"]
    log("u1", "skill", victim, 1)  # a forged or stale log row of u1 pointing at u2's uuid
    log("u1", "chat", chat_uuid("cb"), 1)
    log("u1", "message", row("messages", 1)["uuid"], 1, chat_uuid=chat_uuid("cb"))
    log("u1", "setting", "k", 1)
    result = page(db, "u1")
    assert result["chats"] == {}
    states = {key: r for key, r in result["rows"].items()}
    assert set(states) == {("skill", row("skills", "s1")["uuid"])}
    for state in states.values():
        assert "secret" not in str(state) and "bob" not in str(state)
    assert {r["user_id"] for r in log_rows() if r["seq"] in {e["seq"] for e in result["log"]}} == {"u1"}
    theirs = page(db, "u2")
    assert ("skill", victim) in theirs["rows"]
    assert ("skill", row("skills", "s1")["uuid"]) not in theirs["rows"]


def test_the_chats_of_page_messages_are_embedded_when_they_are_not_rows_of_the_page(db):
    db.ensure_chat_exists("c1", "u1")
    db.add_message("c1", "user", "q")
    db.add_message("c1", "assistant", "a")
    db.update_chat("c1", title="Later")  # the chat's newest log row is beyond the page
    first = page(db, "u1", limit=1)
    assert [e["entity"] for e in first["log"]] == ["message"]
    assert set(first["chats"]) == {chat_uuid("c1")} and first["chats"][chat_uuid("c1")]["title"] == "Later"
    both = page(db, "u1")
    assert both["chats"] == {}


def test_an_empty_user_id_raises(db):
    with pytest.raises(ValueError):
        page(db, "")


def test_unsafe_column_names_are_refused(db):
    columns = {**wire.SELECT_COLUMNS, "skill": ["uuid", "name; DROP TABLE skills"]}
    with pytest.raises(ValueError):
        db.get_sync_page("u1", 0, None, 10, columns)


def test_cursor_checks(db):
    db.add_skill("s1", "one", "d", "i", "u1")
    db.add_skill("s2", "two", "d", "i", "u1")
    entry = page(db, "u1")["log"][0]
    good = sync_log.cursor_check(entry["seq"], entry["nonce"])
    assert len(page(db, "u1", entry["seq"], good)["log"]) == 1
    with pytest.raises(CursorInvalid):
        page(db, "u1", entry["seq"], "00000000" if good != "00000000" else "11111111")  # check mismatch
    with pytest.raises(CursorInvalid):
        page(db, "u1", 999, good)  # above the head
    write("DELETE FROM sync_changes WHERE seq = ?", (entry["seq"],))
    with pytest.raises(CursorInvalid):
        page(db, "u1", entry["seq"], good)  # row missing


def test_a_cursor_taken_before_a_restore_is_invalid_even_when_the_seq_exists_again(db):
    db.add_skill("s1", "one", "d", "i", "u1")
    entry = page(db, "u1")["log"][0]
    old = sync_log.cursor_check(entry["seq"], entry["nonce"])
    write("UPDATE sync_changes SET nonce = 'aaaaaaaaaaaaaaaa' WHERE seq = ?", (entry["seq"],))  # another history, same seq
    with pytest.raises(CursorInvalid):
        page(db, "u1", entry["seq"], old)


def _plans(statements):
    """EXPLAIN QUERY PLAN detail lines of each statement."""
    conn = make_connection()
    try:
        return [(sql, [r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql).fetchall()]) for sql in statements]
    finally:
        conn.close()


def test_no_statement_of_a_page_scans_a_synced_table(db):
    db.ensure_chat_exists("c1", "u1")
    db.add_message("c1", "user", "q")
    db.add_skill("s1", "one", "d", "i", "u1")
    db.create_persona("p", "content", "u1")
    db.add_preference("x", "t", "u1")
    put_setting("u1", "k", 1)
    put_mcp("u1")
    seen = []
    real = sync_ops.make_connection

    def traced():
        conn = real()
        conn.set_trace_callback(seen.append)
        return conn

    sync_ops.make_connection = traced
    try:
        result = page(db, "u1")
        db.get_sync_page("u1", result["log"][0]["seq"], sync_log.cursor_check(result["log"][0]["seq"], result["log"][0]["nonce"]), 10, wire.SELECT_COLUMNS)
    finally:
        sync_ops.make_connection = real
    statements = [s for s in seen if s.lstrip().upper().startswith("SELECT")]
    assert len(statements) >= 8
    for sql, plan in _plans(statements):
        for detail in plan:
            assert not (detail.startswith("SCAN") and "USING" not in detail and "CONSTANT" not in detail), (sql, plan)


def test_the_connection_is_closed_when_a_statement_fails(db):
    closed = []
    real = sync_ops.make_connection

    class Proxy:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, sql, *args):
            if "FROM sync_changes s" in sql:
                raise RuntimeError("boom")
            return self.conn.execute(sql, *args)

        def close(self):
            closed.append(True)
            self.conn.close()

    sync_ops.make_connection = lambda: Proxy(real())
    try:
        with pytest.raises(RuntimeError):
            page(db, "u1")
    finally:
        sync_ops.make_connection = real
    assert closed == [True]


def test_a_log_row_of_an_unknown_entity_is_returned_without_state(db):
    log("u1", "gadget", "g1", 1)
    result = page(db, "u1")
    assert refs(result) == [("gadget", "g1")] and result["rows"] == {}
