"""Tests for `PushTransaction` (backend/database/sync_push_tx.py): append, tombstone, fork, metadata, rollback, serialisation."""
import json
import threading
from unittest.mock import patch

import pytest

from backend.database import sync_log
from backend.database.db_layer import make_connection
from backend.database.sync_push_tx import PushTransaction, lookup_chat
from backend.database.uuid7 import new_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query, row
from backend.sync import forks
from backend.sync.push_parse import parse_push
from backend.sync.tests.push_helpers import at, block, msg, push

U, V = "user-u", "user-v"
NOW = 1_765_000_100_000


@pytest.fixture
def db():
    with migrated_db() as wrapper:
        yield wrapper


def run(user, *blocks, device="dev-1", now=NOW):
    """Plan and apply blocks in one transaction, like `push.py`; returns the apply results."""
    parsed = parse_push(push(*blocks))
    out = []
    with PushTransaction(user, device) as tx:
        for b in parsed.blocks:
            state = tx.chat_state(b)
            state["turn_busy"] = False
            out.append(tx.apply(forks.plan_block(b, state), b, now))
    return out


def seed(db, user=U, chat_id="c1", count=3):
    """A chat made through the real wrappers with `count` alternating user/assistant messages; returns their uuids."""
    db.ensure_chat_exists(chat_id, user)
    for i in range(count):
        db.add_message(chat_id, "user" if i % 2 == 0 else "assistant", f"m{i}")
    return [r["uuid"] for r in query("SELECT uuid FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))]


def chat_dump(chat_id):
    return json.dumps([row("chats", chat_id), query("SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))], sort_keys=True)


def test_append_writes_rows_state_and_log_with_the_device_id(db):
    uuids = seed(db)
    chat = row("chats", "c1")
    db.get_messages("c1")  # warm the caches the push must invalidate
    db.get_chat("c1")
    new = msg(role="assistant", content="pushed")
    before = len(log_rows())
    [result] = run(U, block(chat["uuid"], [new], base={"head_uuid": uuids[-1], "history_rev": 1}, parent_uuid=uuids[-1]))
    assert result["outcome"] == "appended" and result["accepted"][0]["rev"] == 1
    stored = query("SELECT * FROM messages WHERE uuid = ?", (new["uuid"],))[0]
    assert (stored["chat_id"], stored["rev"], stored["parent_type"], stored["name"]) == ("c1", 1, "main", "")
    after = row("chats", "c1")
    assert json.loads(after["message_order_map"])[-1] == {"type": "message", "id": stored["id"]}
    assert after["last_assistant_id"] == stored["id"] and after["history_rev"] == 1 and after["rev"] == chat["rev"]
    added = log_rows()[before:]
    assert [(r["entity"], r["ref"], r["origin_device_id"]) for r in added] == [("message", new["uuid"], "dev-1")]
    assert [m["content"] for m in db.get_messages("c1")][-1] == "pushed"  # the cached read was invalidated
    assert db.get_chat("c1")["timestamp"] == after["timestamp"]


def test_a_fork_clamps_the_chat_timestamp_to_now(db):
    seed(db)
    future = msg(created_at=NOW + 10 * 86_400_000)
    run(U, block(row("chats", "c1")["uuid"], [future], base=None))  # forked (no base): the fork carries the clamped stamp
    fork = query("SELECT timestamp FROM chats WHERE forked_from IS NOT NULL")[0]
    assert fork["timestamp"] == NOW / 1000
    assert query("SELECT timestamp FROM messages WHERE uuid = ?", (future["uuid"],))[0]["timestamp"] == (NOW + 10 * 86_400_000) / 1000


def test_created_chat_has_uuid_as_id_one_log_row_and_meta(db):
    chat = new_uuid7()
    first, second = msg(), msg(role="assistant")
    [result] = run(U, block(chat, [first, second], meta={"title": at("Trip", 5), "temperature": at(0.5, 5)}))
    assert result["outcome"] == "created" and result["id"] == chat
    created = row("chats", chat)
    assert (created["uuid"], created["user_id"], created["title"], created["temperature"], created["rev"]) == (chat, U, "Trip", 0.5, 1)
    assert json.loads(created["field_ts"]) == {"title": 5, "temperature": 5}
    assert [r["entity"] for r in log_rows()] == ["chat", "message", "message"]
    assert [e["id"] for e in json.loads(created["message_order_map"])] == [r["ord"] for r in result["accepted"]]


def test_tombstone_path_bumps_history_once_and_keeps_derived_state(db):
    uuids = seed(db, count=4)
    chat = row("chats", "c1")
    anchor = row("messages", 3)["id"]
    conn = make_connection()
    conn.execute("INSERT INTO sub_agent_messages (chat_id, parent_message_id, parent_type, agent_name, sequence_order, role, content) "
                 "VALUES ('c1', ?, 'agent', 'agent', 0, 'assistant', 'x')", (anchor,))
    conn.execute("INSERT INTO collections (chat_id, parent_message_id, parent_type, collection_type, items) VALUES ('c1', ?, 'main', 'k', '[]')", (anchor,))
    conn.commit()
    conn.close()
    db.get_messages("c1", anchor, "agent")
    new = msg()
    [result] = run(U, block(chat["uuid"], [new], base={"head_uuid": uuids[-1], "history_rev": 1}, parent_uuid=uuids[1]))
    assert result["outcome"] == "appended"
    gone = query("SELECT uuid, deleted_at, rev FROM messages WHERE chat_id = 'c1' AND deleted_at IS NOT NULL ORDER BY id")
    assert [g["uuid"] for g in gone] == uuids[2:] and all(g["rev"] == 2 for g in gone)
    after = row("chats", "c1")
    assert after["history_rev"] == chat["history_rev"] + 1 and after["rev"] == chat["rev"] + 1
    live = query("SELECT id, role FROM messages WHERE chat_id = 'c1' AND deleted_at IS NULL ORDER BY id")
    assert [e["id"] for e in json.loads(after["message_order_map"])] == [m["id"] for m in live]
    assert after["last_user_id"] == [m["id"] for m in live if m["role"] == "user"][-1]
    assert after["last_assistant_id"] == [m["id"] for m in live if m["role"] == "assistant"][-1]
    assert query("SELECT 1 FROM sub_agent_messages") == [] and query("SELECT 1 FROM collections") == []
    assert [m["content"] for m in db.get_messages("c1")] == ["m0", "m1", "hi"]  # caches are stale-free
    assert db.get_messages("c1", anchor, "agent") == []


def test_explicit_tombstones_of_other_chats_and_foreign_uuids_are_ignored(db):
    mine = seed(db, U, "c1", 2)
    theirs = seed(db, V, "c2", 2)
    other = seed(db, U, "c3", 2)
    [result] = run(U, block(row("chats", "c1")["uuid"], [], tombstones=[theirs[0], other[0], new_uuid7()]))
    assert result["outcome"] == "unchanged"
    assert query("SELECT 1 FROM messages WHERE deleted_at IS NOT NULL") == []
    [result] = run(U, block(row("chats", "c1")["uuid"], [], tombstones=[mine[1]]))
    assert result["outcome"] == "appended" and row("messages", 2)["deleted_at"] is not None


def test_tombstones_null_the_compression_boundary_and_reset_research(db):
    uuids = seed(db, count=3)
    conn = make_connection()
    conn.execute("UPDATE chats SET history_compression = ?, research_state = 'ongoing' WHERE id = 'c1'",
                 (json.dumps({"boundary_message_id": 2}),))
    conn.commit()
    conn.close()
    run(U, block(row("chats", "c1")["uuid"], [], tombstones=[uuids[1]]))
    after = row("chats", "c1")
    assert after["history_compression"] is None and after["research_state"] == "none"


def test_fork_copies_the_prefix_metadata_and_leaves_the_original_untouched(db):
    T = sync_log.now_ms() + 10_000  # after the stamps the test's own web writes made
    uuids = seed(db, count=4)
    db.update_chat("c1", title="Original", temperature=0.2)
    before_log = len(log_rows("chat", row("chats", "c1")["uuid"]))
    snapshot = chat_dump("c1")
    chat = row("chats", "c1")
    new = msg()
    [result] = run(U, block(chat["uuid"], [new], base={"head_uuid": uuids[0], "history_rev": 1}, parent_uuid=uuids[1],
                            tombstones=[uuids[0]], meta={"title": at("Pushed", 10**14)}), now=T)
    assert result["outcome"] == "forked"
    assert chat_dump("c1") == snapshot and len(log_rows("chat", chat["uuid"])) == before_log  # original byte-identical
    fork = result["fork"]
    created = row("chats", fork["id"])
    assert (created["forked_from"], created["fork_point"], created["user_id"], created["rev"], created["history_rev"]) == \
        (chat["uuid"], uuids[1], U, 1, 1)
    assert created["title"] == "Pushed" and created["temperature"] == 0.2  # LWW values copied, block meta on top
    stamps = json.loads(created["field_ts"])
    assert stamps["temperature"] == json.loads(chat["field_ts"])["temperature"] and stamps["title"] == T + 300_000  # clamped to server time + 5 minutes
    copied = query("SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (fork["id"],))
    assert [c["content"] for c in copied] == ["m1", "hi"]  # m0 was in `tombstones`, m2/m3 are after the fork point
    assert [p["from"] for p in fork["prefix"]] == [uuids[1]] and fork["prefix"][0]["to"] == copied[0]["uuid"]
    assert copied[0]["uuid"] not in uuids and copied[0]["rev"] == 1
    assert fork["head_uuid"] == new["uuid"] and fork["fork_point"] == uuids[1]
    assert result["accepted"] == [{"uuid": new["uuid"], "ord": copied[1]["id"], "rev": 1}]


def test_fork_derived_state_is_rebuilt_not_copied(db):
    uuids = seed(db, count=3)
    conn = make_connection()
    conn.execute("UPDATE chats SET history_compression = '{\"boundary_message_id\": 1}', research_state = 'ongoing', "
                 "workspace_id = NULL, persona_snapshot = 'persona', is_temporary = 0 WHERE id = 'c1'")
    conn.commit()
    conn.close()
    [result] = run(U, block(row("chats", "c1")["uuid"], [msg(role="assistant")], base=None, parent_uuid=uuids[1]))
    fork = row("chats", result["fork"]["id"])
    msgs = query("SELECT id, role FROM messages WHERE chat_id = ? ORDER BY id", (fork["id"],))
    assert [e["id"] for e in json.loads(fork["message_order_map"])] == [m["id"] for m in msgs]
    assert fork["history_compression"] is None and fork["research_state"] == "none" and fork["persona_snapshot"] == "persona"
    assert fork["last_user_id"] == msgs[0]["id"] and fork["last_assistant_id"] == msgs[-1]["id"]
    woven = db.get_message_order_map(fork["id"])
    assert [e["id"] for e in woven] == [m["id"] for m in msgs] and [m["content"] for m in db.get_messages(fork["id"])] == ["m0", "m1", "hi"]


def test_fork_at_a_tombstoned_attach_point_uses_the_nearest_live_message_and_chat_start_gives_null(db):
    uuids = seed(db, count=3)
    db.delete_message("c1", row("messages", 3)["id"])  # tombstones m2
    [result] = run(U, block(row("chats", "c1")["uuid"], [msg()], base=None, parent_uuid=uuids[2]))
    assert result["fork"]["fork_point"] == uuids[1]
    [result] = run(U, block(row("chats", "c1")["uuid"], [msg()], base=None, parent_uuid=None))
    assert result["fork"]["fork_point"] is None and result["fork"]["prefix"] == []


def test_parent_ids_are_remapped_into_the_fork(db):
    uuids = seed(db, count=2)
    child = db.add_message("c1", "assistant", "child", parent_id=row("messages", 1)["id"])
    child_uuid = row("messages", child)["uuid"]
    [result] = run(U, block(row("chats", "c1")["uuid"], [msg()], base=None, parent_uuid=child_uuid))
    copied = query("SELECT id, parent_id, content FROM messages WHERE chat_id = ? ORDER BY id", (result["fork"]["id"],))
    assert copied[2]["content"] == "child" and copied[2]["parent_id"] == copied[0]["id"]
    assert query("SELECT parent_id FROM messages WHERE id = ?", (child,))[0]["parent_id"] == 1


def test_metadata_is_last_writer_wins_and_bumps_rev_only_on_a_changed_value(db):
    T = sync_log.now_ms() + 10_000  # after the stamps the test's own web writes made
    seed(db)
    uuid = row("chats", "c1")["uuid"]
    base_rev = row("chats", "c1")["rev"]
    [r] = run(U, block(uuid, meta={"title": at("A", T + 100)}), now=T)
    assert r["outcome"] == "appended" and row("chats", "c1")["title"] == "A" and row("chats", "c1")["rev"] == base_rev + 1
    [r] = run(U, block(uuid, meta={"title": at("B", T + 100)}), now=T)  # tie keeps the server value
    assert r["outcome"] == "unchanged" and row("chats", "c1")["title"] == "A"
    [r] = run(U, block(uuid, meta={"title": at("C", T + 99)}), now=T)
    assert r["outcome"] == "unchanged" and row("chats", "c1")["title"] == "A"
    logged = len(log_rows("chat", uuid))
    [r] = run(U, block(uuid, meta={"title": at("A", T + 200)}), now=T)  # same value, newer stamp: only the stamp moves
    assert r["outcome"] == "unchanged" and row("chats", "c1")["rev"] == base_rev + 1 and len(log_rows("chat", uuid)) == logged
    assert json.loads(row("chats", "c1")["field_ts"])["title"] == T + 200
    [r] = run(U, block(uuid, meta={"title": at("D", T + 300)}), now=T)
    assert row("chats", "c1")["title"] == "D" and row("chats", "c1")["rev"] == base_rev + 2 and len(log_rows("chat", uuid)) == logged + 1
    assert db.get_chat("c1")["title"] == "D"


def test_the_lww_chat_fields_are_the_synced_columns(db):
    from backend.sync.push_parse import META_FIELDS
    assert {column for column, _ in META_FIELDS.values()} == set(sync_log.SYNCED_COLUMNS["chat"])


def test_an_exception_rolls_back_everything(db):
    uuids = seed(db)
    uuid = row("chats", "c1")["uuid"]
    before = (chat_dump("c1"), len(log_rows()))
    first, second = block(uuid, [msg()], base={"head_uuid": uuids[-1], "history_rev": 1}, parent_uuid=uuids[-1]), block(new_uuid7(), [msg()])
    calls = {"n": 0}
    real = sync_log.log_messages

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("boom")
        return real(*a, **kw)

    with patch("backend.database.sync_push_tx.sync_log.log_messages", side_effect=flaky):
        with pytest.raises(RuntimeError):
            with PushTransaction(U) as tx:
                for b in parse_push(push(first, second)).blocks:
                    state = tx.chat_state(b)
                    state["turn_busy"] = False
                    tx.apply(forks.plan_block(b, state), b, NOW)
                tx.save_push(new_uuid7(), "h", "{}", NOW)
    assert (chat_dump("c1"), len(log_rows())) == before and query("SELECT 1 FROM sync_pushes") == []
    run(U, first, second)  # a later clean run completes
    assert len(query("SELECT 1 FROM messages")) == 5


def test_two_threads_against_one_base_one_appends_and_one_forks(db):
    uuids = seed(db)
    uuid = row("chats", "c1")["uuid"]
    base = {"head_uuid": uuids[-1], "history_rev": 1}
    barrier = threading.Barrier(2)
    outcomes, statements = [], []

    def worker():
        barrier.wait()
        outcomes.append(run(U, block(uuid, [msg()], base=base, parent_uuid=uuids[-1]))[0]["outcome"])

    real_connect = make_connection

    def recording():
        conn = real_connect()
        log = []
        statements.append(log)
        conn.set_trace_callback(lambda sql: log.append(sql.split()[0:2]))
        return conn

    with patch("backend.database.sync_push_tx.make_connection", side_effect=recording):
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert sorted(outcomes) == ["appended", "forked"]
    # the state read happens inside the write lock: a BEGIN IMMEDIATE precedes the first SELECT of every transaction
    reads = [[i for i, s in enumerate(log) if s[0] == "SELECT"] for log in statements]
    assert len(statements) == 2 and all(log[0] == ["BEGIN", "IMMEDIATE"] and log.index(["BEGIN", "IMMEDIATE"]) < min(r) for log, r in zip(statements, reads))


def test_purge_expired_pushes_deletes_only_this_users_old_rows(db):
    day = 86_400_000
    conn = make_connection()
    for user, push_id, created in ((U, "old", NOW - 31 * day), (U, "new", NOW - 29 * day), (V, "old", NOW - 31 * day)):
        conn.execute("INSERT INTO sync_pushes VALUES (?, ?, 'h', '{}', ?)", (user, push_id, created))
    conn.commit()
    conn.close()
    with PushTransaction(U) as tx:
        assert tx.purge_expired_pushes(NOW) == 1
    assert sorted((r["user_id"], r["push_id"]) for r in query("SELECT * FROM sync_pushes")) == [(U, "new"), (V, "old")]


def test_stored_push_and_save_push_round_trip(db):
    with PushTransaction(U) as tx:
        assert tx.stored_push("p1") is None
        tx.save_push("p1", "hash", '{"a": 1}', NOW)
    with PushTransaction(U) as tx:
        assert tx.stored_push("p1") == ("hash", '{"a": 1}')
    with PushTransaction(V) as tx:
        assert tx.stored_push("p1") is None


def test_another_users_rows_are_never_touched_or_described(db):
    theirs = seed(db, V, "c2", 2)
    their_chat = row("chats", "c2")["uuid"]
    snapshot = chat_dump("c2")
    # same content, forged uuids: a foreign message uuid and a foreign chat uuid are conflicts and write nothing
    with PushTransaction(U) as tx:
        for b in parse_push(push(block(their_chat, [msg()]), block(messages=[msg(theirs[0])]))).blocks:
            state = tx.chat_state(b)
            assert forks.plan_block(b, {**state, "turn_busy": False}).code == "uuid_conflict"
            assert state["head_uuid"] is None and state["chat_id"] is None  # nothing of the foreign chat leaks
    assert chat_dump("c2") == snapshot


def test_chat_state_classifies_known_elsewhere_and_new_messages(db):
    mine = seed(db, U, "c1", 2)
    other = seed(db, U, "c3", 1)
    chat = row("chats", "c1")["uuid"]
    fresh = msg()
    b = parse_push(push(block(chat, [msg(mine[0]), msg(other[0]), fresh], parent_uuid=mine[1]))).blocks[0]
    with PushTransaction(U) as tx:
        state = tx.chat_state(b)
    assert state["messages"] == {mine[0]: "known", other[0]: "elsewhere"} and state["elsewhere_chat"] == {other[0]: row("chats", "c3")["uuid"]}
    assert (state["head_uuid"], state["parent_in_chat"], state["history_rev"], state["chat_id"]) == (mine[1], True, 1, "c1")


def test_chat_state_reports_an_id_collision_for_a_legacy_chat_whose_uuid_differs(db):
    seed(db, U, "legacy-1", 1)
    other_uuid = row("chats", "legacy-1")["uuid"]
    assert other_uuid != "legacy-1"
    b = parse_push(push(block(new_uuid7()))).blocks[0]
    b.uuid = "legacy-1"  # a uuid equal to an existing REST id
    with PushTransaction(U) as tx:
        state = tx.chat_state(b)
    assert state["id_collision"] is True and state["exists"] is False


def test_lookup_chat_reports_ownership_without_the_row(db):
    seed(db, V, "c2", 1)
    uuid = row("chats", "c2")["uuid"]
    conn = make_connection()
    try:
        c = conn.cursor()
        assert lookup_chat(c, U, uuid) == {"exists": True, "owner_is_caller": False, "by_uuid": True, "id": None, "deleted_at": None,
                                           "history_rev": None}
        mine = lookup_chat(c, V, uuid)
        assert (mine["owner_is_caller"], mine["id"], mine["by_uuid"]) == (True, "c2", True)
        assert lookup_chat(c, V, "c2")["by_uuid"] is False  # found by REST id only
        assert lookup_chat(c, V, new_uuid7())["exists"] is False
    finally:
        conn.close()


def test_record_deleted_chat_is_idempotent_and_logged(db):
    chat = new_uuid7()
    with PushTransaction(U, "dev-1") as tx:
        assert tx.record_deleted_chat(chat, NOW) is True
        assert tx.record_deleted_chat(chat, NOW) is False
    created = row("chats", chat)
    assert (created["deleted_at"], created["user_id"], created["rev"]) == (NOW, U, 1)
    assert [(r["entity"], r["origin_device_id"]) for r in log_rows("chat", chat)] == [("chat", "dev-1")]
    with PushTransaction(V) as tx:
        assert tx.record_deleted_chat(chat, NOW) is False  # another user's uuid: nothing recorded


def test_chat_head_reports_history_rev_and_head(db):
    uuids = seed(db)
    with PushTransaction(U) as tx:
        assert tx.chat_head(row("chats", "c1")["uuid"]) == (1, uuids[-1])
        assert tx.chat_head(new_uuid7()) == (None, None)
    with PushTransaction(V) as tx:
        assert tx.chat_head(row("chats", "c1")["uuid"]) == (None, None)


def test_user_id_is_required():
    with pytest.raises(ValueError):
        PushTransaction("")


def test_forking_a_long_chat_copies_every_message(db):
    conn = make_connection()
    conn.execute("INSERT INTO chats (id, uuid, user_id, title) VALUES ('big', ?, ?, 't')", (new_uuid7(), U))
    rows = [("big", "user" if i % 2 == 0 else "assistant", f"message {i}", new_uuid7()) for i in range(5000)]
    conn.executemany("INSERT INTO messages (chat_id, role, content, uuid) VALUES (?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()
    uuid = row("chats", "big")["uuid"]
    [result] = run(U, block(uuid, [msg()], base=None, parent_uuid=rows[-1][3]))
    assert result["outcome"] == "forked" and len(result["fork"]["prefix"]) == 5000


def test_a_corrupt_order_map_fails_the_push_and_writes_nothing(db):
    uuids = seed(db, count=2)
    conn = make_connection()
    conn.execute("UPDATE chats SET message_order_map = '{broken' WHERE id = 'c1'")
    conn.commit()
    conn.close()
    before = chat_dump("c1")
    with pytest.raises(ValueError):
        run(U, block(row("chats", "c1")["uuid"], [msg()], base={"head_uuid": uuids[-1], "history_rev": 1}, parent_uuid=uuids[-1]))
    assert chat_dump("c1") == before
    conn = make_connection()
    conn.execute("UPDATE chats SET message_order_map = '{}' WHERE id = 'c1'")  # valid JSON, not a list
    conn.commit()
    conn.close()
    with pytest.raises(ValueError):
        run(U, block(row("chats", "c1")["uuid"], [msg()], base={"head_uuid": uuids[-1], "history_rev": 1}, parent_uuid=uuids[-1]))


def test_a_corrupt_compression_column_fails_a_tombstoning_push(db):
    uuids = seed(db, count=2)
    conn = make_connection()
    conn.execute("UPDATE chats SET history_compression = '{broken' WHERE id = 'c1'")
    conn.commit()
    conn.close()
    with pytest.raises(ValueError):
        run(U, block(row("chats", "c1")["uuid"], [], tombstones=[uuids[1]]))
    assert row("messages", 2)["deleted_at"] is None
