"""Tests for `backend/sync/push.py`: `handle_push` over a real temporary database, every outcome of `docs/sync.md`."""
import json
from unittest.mock import patch

import pytest

from backend.database import sync_log
from backend.database.db_layer import make_connection
from backend.database.uuid7 import new_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query, row
from backend.sync import push as push_module
from backend.sync.errors import SyncRequestError
from backend.sync.push import handle_push
from backend.sync.tests.push_helpers import at, block, msg, push

U, V = "user-u", "user-v"


@pytest.fixture
def db():
    with migrated_db() as wrapper:
        calls = []

        def fake_delete(chat_id):
            calls.append(chat_id)
            wrapper.delete_chat(chat_id)
            return True

        with patch("backend.sync.push.db", wrapper), patch("backend.sync.push.server_hooks.delete_chat_fully", side_effect=fake_delete), \
                patch("backend.sync.push.server_hooks.turn_running", return_value=False):
            wrapper.delete_calls = calls
            yield wrapper


def seed(db, user=U, chat_id="c1", count=2):
    db.ensure_chat_exists(chat_id, user)
    for i in range(count):
        db.add_message(chat_id, "user" if i % 2 == 0 else "assistant", f"m{i}")
    return row("chats", chat_id)["uuid"], [r["uuid"] for r in query("SELECT uuid FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,))]


def go(body, user=U, device=None):
    return handle_push(user, device, body)


def result(body, **kw):
    return go(body, **kw)[0]["results"][0]


def test_created_appended_and_unchanged(db):
    chat = new_uuid7()
    first = msg()
    created = result(push(block(chat, [first], meta={"title": at("Hello", 5)})))
    assert (created["outcome"], created["id"], created["head_uuid"], created["history_rev"]) == ("created", chat, first["uuid"], 1)
    second = msg(role="assistant")
    appended = result(push(block(chat, [second], base={"head_uuid": first["uuid"], "history_rev": 1}, parent_uuid=first["uuid"])))
    assert appended["outcome"] == "appended" and appended["head_uuid"] == second["uuid"] and appended["accepted"][0]["uuid"] == second["uuid"]
    assert result(push(block(chat, [])))["outcome"] == "unchanged"
    assert db.get_chat(chat)["title"] == "Hello"


def test_fork_result_carries_the_prefix_and_the_original_head(db):
    chat, uuids = seed(db)
    out = result(push(block(chat, [msg()], base={"head_uuid": uuids[0], "history_rev": 1}, parent_uuid=uuids[0])))
    assert out["outcome"] == "forked" and out["head_uuid"] == uuids[-1]  # top level describes the original
    assert out["fork"]["forked_from"] == chat and out["fork"]["fork_point"] == uuids[0] and out["fork"]["prefix"][0]["from"] == uuids[0]


def test_a_rejected_block_does_not_stop_the_others(db):
    good = block(new_uuid7(), [msg()])
    bad = block("nope", [msg()])
    response = go(push(bad, good))[0]
    assert [r["outcome"] for r in response["results"]] == ["rejected", "created"]
    assert response["results"][0] == {"chat_uuid": "nope", "outcome": "rejected", "code": "invalid_uuid"}


def test_foreign_uuids_are_rejected_without_detail_and_write_nothing(db):
    _, theirs = seed(db, V, "c2")
    their_chat = row("chats", "c2")["uuid"]
    before = len(log_rows())
    out = go(push(block(their_chat, [msg()]), block(new_uuid7(), [msg(theirs[0])])))[0]["results"]
    assert out == [{"chat_uuid": their_chat, "outcome": "rejected", "code": "uuid_conflict"},
                   {"chat_uuid": out[1]["chat_uuid"], "outcome": "rejected", "code": "uuid_conflict"}]
    assert len(log_rows()) == before and query("SELECT 1 FROM chats WHERE user_id = ?", (U,)) == []


def test_exists_elsewhere_names_the_chat_and_creates_nothing(db):
    chat, uuids = seed(db)
    new_chat = new_uuid7()
    out = result(push(block(new_chat, [msg(uuids[0])])))
    assert out["outcome"] == "exists_elsewhere" and out["moved_to"] == chat
    assert row("chats", new_chat) is None


def test_delete_block_outcomes_live_already_deleted_unknown_and_foreign(db):
    chat, _ = seed(db)
    seed(db, V, "c2")
    theirs = row("chats", "c2")["uuid"]
    unknown = new_uuid7()
    out = go(push({"uuid": chat, "deleted": True}, {"uuid": unknown, "deleted": True}, {"uuid": theirs, "deleted": True}))[0]["results"]
    assert [r["outcome"] for r in out] == ["deleted", "deleted", "rejected"] and out[2]["code"] == "uuid_conflict"
    assert db.delete_calls == ["c1"]  # no hook call for the unknown or the foreign chat
    assert row("chats", "c1")["deleted_at"] is not None and row("chats", "c2")["deleted_at"] is None
    assert row("chats", unknown)["deleted_at"] is not None
    revs = (row("chats", "c1")["rev"], len(log_rows("chat", chat)))
    again = result(push({"uuid": chat, "deleted": True}))
    assert again["outcome"] == "deleted" and db.delete_calls == ["c1"]
    assert (row("chats", "c1")["rev"], len(log_rows("chat", chat))) == revs  # no second rev bump or log row


def test_delete_wins_after_a_remote_change_and_later_pushes_get_chat_deleted(db):
    chat, uuids = seed(db)
    db.add_message("c1", "assistant", "remote change")
    assert result(push({"uuid": chat, "deleted": True, "base": {"head_uuid": uuids[0], "history_rev": 0}}))["outcome"] == "deleted"
    later = result(push(block(chat, [msg()], base=None, parent_uuid=uuids[0])))
    assert later["outcome"] == "chat_deleted" and later["accepted"] == []
    unknown = new_uuid7()
    go(push({"uuid": unknown, "deleted": True}))
    assert result(push(block(unknown, [msg()])))["outcome"] == "chat_deleted"
    assert result(push({"uuid": "bad", "deleted": True})) == {"chat_uuid": "bad", "outcome": "rejected", "code": "invalid_uuid"}


def test_a_non_v7_delete_uuid_is_rejected_at_parse_level(db):
    assert result(push({"uuid": "legacy-1", "deleted": True}))["code"] == "invalid_uuid"


def test_delete_block_whose_uuid_is_another_chats_rest_id_under_a_different_uuid_is_a_conflict(db):
    other = new_uuid7()
    seed(db, V, other)
    conn = make_connection()
    conn.execute("UPDATE chats SET uuid = ? WHERE id = ?", (new_uuid7(), other))
    conn.commit()
    conn.close()
    db.delete_calls.clear()
    assert result(push({"uuid": other, "deleted": True}))["code"] == "uuid_conflict" and db.delete_calls == []


def test_a_delete_whose_turn_will_not_stop_is_409_turn_active_and_applies_nothing_else(db):
    chat, _ = seed(db)
    other = new_uuid7()
    with patch("backend.sync.push.server_hooks.delete_chat_fully", return_value=False):
        with pytest.raises(SyncRequestError) as e:
            go(push({"uuid": chat, "deleted": True}, block(other, [msg()])))
    assert (e.value.status, e.value.code) == (409, "turn_active")
    assert row("chats", other) is None and query("SELECT 1 FROM sync_pushes") == []


def test_a_committed_delete_followed_by_a_failing_main_transaction_replays_cleanly(db):
    chat, _ = seed(db)
    other = new_uuid7()
    body = push({"uuid": chat, "deleted": True}, block(other, [msg()]))
    with patch("backend.sync.push._apply_block", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            go(body)
    assert row("chats", "c1")["deleted_at"] is not None and row("chats", other) is None and query("SELECT 1 FROM sync_pushes") == []
    response, replayed = go(body)
    assert [r["outcome"] for r in response["results"]] == ["deleted", "created"] and replayed is False
    assert db.delete_calls == ["c1"]


def test_replay_returns_the_stored_response_and_writes_nothing(db):
    body = push(block(new_uuid7(), [msg()]))
    first, replayed = go(body)
    assert replayed is False
    snapshot = (len(log_rows()), query("SELECT count(*) AS n FROM messages")[0]["n"])
    def reverse(value):  # a client that re-serialises the same entry with its keys in another order
        if isinstance(value, dict):
            return {k: reverse(v) for k, v in reversed(list(value.items()))}
        return [reverse(v) for v in value] if isinstance(value, list) else value

    reordered = reverse(body)
    assert list(reordered) != list(body)
    again, replayed = go(reordered)
    assert replayed is True and again == first
    assert (len(log_rows()), query("SELECT count(*) AS n FROM messages")[0]["n"]) == snapshot


def test_same_push_id_with_a_changed_body_is_push_id_reuse(db):
    body = push(block(new_uuid7(), [msg()]))
    go(body)
    changed = {**body, "chats": [{**body["chats"][0], "meta": {"title": at("x", 1)}}]}
    with pytest.raises(SyncRequestError) as e:
        go(changed)
    assert (e.value.status, e.value.code) == (409, "push_id_reuse")


def test_replay_of_the_stored_row_inside_the_transaction_wins_a_race(db):
    body = push(block(new_uuid7(), [msg()]))
    first, _ = go(body)
    with patch("backend.sync.push.db.get_stored_push", return_value=None):  # the fast path missed: the transaction finds the row
        again, replayed = go(body)
    assert replayed is True and again == first


def test_old_push_rows_are_purged_by_the_next_new_push_and_an_expired_replay_is_harmless(db):
    body = push(block(new_uuid7(), [msg()]))
    go(body)
    conn = make_connection()
    conn.execute("UPDATE sync_pushes SET created_at = 1")
    conn.commit()
    conn.close()
    assert go(body)[1] is True  # not purged yet: an old row still replays until a new push purges it
    go(push())  # any new push deletes the user's rows older than the retention
    assert query("SELECT push_id FROM sync_pushes WHERE push_id = ?", (body["push_id"],)) == []
    response, replayed = go(body)
    assert replayed is False and response["results"][0]["outcome"] == "unchanged"  # the message uuids make the re-apply harmless


def test_entity_items_are_not_supported_without_an_applier(db):
    item = {"uuid": new_uuid7(), "fields": {}}
    memory = {"uuid": new_uuid7(), "fields": {}}
    with patch.dict(push_module.ENTITY_APPLIERS, clear=True):
        out = go(push(entities={"skills": [item], "memories": [memory], "personas": [{"uuid": "p"}]}))[0]["entities"]
    assert out == {"skills": [{"ref": item["uuid"], "outcome": "rejected", "reason": "not_supported"}],
                   "personas": [{"ref": "p", "outcome": "rejected", "reason": "not_supported"}],
                   "memories": [{"ref": memory["uuid"], "outcome": "rejected", "reason": "not_supported"}]}


def test_a_registered_applier_runs_inside_the_transaction_and_its_failure_rolls_back_the_chats(db):
    seen = {}

    def applier(tx, user_id, device_id, items, now_ms):
        seen["args"] = (user_id, device_id, items)
        return [{"ref": "x", "outcome": "accepted", "rev": 1}]

    chat = new_uuid7()
    with patch.dict(push_module.ENTITY_APPLIERS, {"skills": applier}):
        out = go(push(block(chat, [msg()]), entities={"skills": [{"uuid": new_uuid7()}]}), device="dev-9")[0]
    assert out["entities"]["skills"][0]["outcome"] == "accepted" and seen["args"][:2] == (U, "dev-9")

    def failing(*a, **kw):
        raise RuntimeError("boom")

    other = new_uuid7()
    with patch.dict(push_module.ENTITY_APPLIERS, {"skills": failing}):
        with pytest.raises(RuntimeError):
            go(push(block(other, [msg()]), entities={"skills": [{"uuid": new_uuid7()}]}))
    assert row("chats", other) is None


def test_a_busy_turn_forks_even_when_the_chat_uuid_differs_from_its_rest_id(db):
    chat, uuids = seed(db, U, "legacy-1")
    assert chat != "legacy-1"
    base = {"head_uuid": uuids[-1], "history_rev": 1}
    with patch("backend.sync.push.server_hooks.turn_running", side_effect=lambda chat_id: chat_id == "legacy-1") as running:
        out = result(push(block(chat, [msg()], base=base, parent_uuid=uuids[-1])))
    assert out["outcome"] == "forked" and running.call_args[0] == ("legacy-1",)
    assert result(push(block(chat, [msg()], base=base, parent_uuid=uuids[-1])))["outcome"] == "appended"  # no turn: clean


def test_log_rows_carry_the_device_id_for_appends_but_not_for_deletes(db):
    chat, uuids = seed(db)
    go(push(block(chat, [msg()], base={"head_uuid": uuids[-1], "history_rev": 1}, parent_uuid=uuids[-1])), device="dev-1")
    appended = [r for r in log_rows("message") if r["origin_device_id"]]
    assert [r["origin_device_id"] for r in appended] == ["dev-1"]
    go(push({"uuid": chat, "deleted": True}), device="dev-1")
    assert log_rows("chat", chat)[-1]["origin_device_id"] is None


def test_server_time_and_push_id_are_in_the_response(db):
    body = push()
    response, _ = go(body)
    assert response["push_id"] == body["push_id"] and response["results"] == [] and abs(response["server_time"] - sync_log.now_ms()) < 5000


def test_a_block_with_a_malformed_uuid_is_rejected_per_block_not_a_500(db):
    good = block(new_uuid7(), [msg()])
    out = go(push(block(["x"]), block({"a": 1}), block(5), good))[0]["results"]
    assert [r["outcome"] for r in out] == ["rejected", "rejected", "rejected", "created"]
    assert {r["code"] for r in out[:3]} == {"invalid_uuid"}


def test_a_delete_whose_chat_appeared_after_the_probe_still_wins(db):
    chat = new_uuid7()
    seed_chat = seed(db, U, chat)[0]  # the chat exists by the time the transaction runs
    real = db.lookup_sync_chat
    calls = {"n": 0}

    def stale_first(user_id, uuid):
        calls["n"] += 1
        return {"exists": False, "owner_is_caller": False, "by_uuid": False, "id": None, "deleted_at": None, "history_rev": None} \
            if calls["n"] == 1 else real(user_id, uuid)

    with patch.object(db, "lookup_sync_chat", side_effect=stale_first):
        out = result(push({"uuid": seed_chat, "deleted": True}))
    assert out["outcome"] == "deleted" and db.delete_calls == [chat] and row("chats", chat)["deleted_at"] is not None
