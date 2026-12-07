"""Tests for backend.database.sync_entity_tx: the one writer of rev, field_ts, tombstones and log rows of settings and MCP definitions."""
import json
import sqlite3

import pytest

from backend.database import sync_entity_tx as tx
from backend.database.db_layer import make_connection
from backend.database.uuid7 import new_uuid7
from backend.user_data.validators import UserDataError
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query

S, M = tx.TABLES["setting"], tx.TABLES["mcp_server"]
U, V = "user-u", "user-v"


@pytest.fixture
def db():
    with migrated_db() as wrapper:
        yield wrapper


def run(fn):
    """Run `fn(cursor)` in one transaction like a wrapper write."""
    conn = make_connection()
    try:
        c = conn.cursor()
        c.execute("BEGIN IMMEDIATE")
        try:
            out = fn(c)
            conn.commit()
            return out
        except Exception:
            conn.rollback()
            raise
    finally:
        conn.close()


def srow(user=U, key="theme"):
    return query("SELECT * FROM user_settings WHERE user_id = ? AND key = ?", (user, key))[0]


def mrow(ref, user=U):
    return query("SELECT * FROM mcp_servers WHERE user_id = ? AND uuid = ?", (user, ref))[0]


def mcp(**kw):
    return {"name": "n", "url": "https://h/", "command": None, "args": "[]", "enabled": 1, **kw}


def test_descriptors_name_real_columns(db):
    for desc in tx.TABLES.values():
        names = {r["name"] for r in query(f"PRAGMA table_info({desc.table})")}
        assert {desc.identity, "rev", "deleted_at", "field_ts", "user_id", desc.time_column, *desc.columns} <= names


def test_create_writes_the_row_rev_1_stamps_and_one_log_row(db):
    out = run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"dark"'}, 5000, "dev-1"))
    assert (out.outcome, out.rev) == ("created", 1)
    r = srow()
    assert (r["value"], r["rev"], r["deleted_at"], r["updated_at"]) == ('"dark"', 1, None, 5000)
    assert json.loads(r["field_ts"]) == {"value": 5000}
    log = log_rows("setting")
    assert len(log) == 1 and (log[0]["ref"], log[0]["chat_uuid"], log[0]["rev"], log[0]["origin_device_id"], log[0]["user_id"]) == (
        "theme", None, 1, "dev-1", U)


def test_mcp_create_uses_defaults_and_stamps_every_column(db):
    ref = new_uuid7()
    run(lambda c: tx.write_fields(c, M, U, ref, {"name": "n", "url": "https://h/"}, 7000))
    r = mrow(ref)
    assert (r["args"], r["enabled"], r["command"], r["created_at"], r["rev"]) == ("[]", 1, None, 7000, 1)
    assert json.loads(r["field_ts"]) == {"name": 7000, "url": 7000, "command": 7000, "args": 7000, "enabled": 7000}  # every column is stamped


def test_a_changed_value_bumps_rev_once_and_logs_once(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"dark"'}, 1000))
    out = run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"light"'}, 2000, "d"))
    assert (out.outcome, out.rev) == ("changed", 2)
    r = srow()
    assert (r["value"], r["rev"], r["updated_at"]) == ('"light"', 2, 2000)
    assert [(x["rev"], x["origin_device_id"]) for x in log_rows("setting")] == [(1, None), (2, "d")]


def test_an_equal_value_moves_the_stamp_only(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"dark"'}, 1000))
    out = run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"dark"'}, 2000))
    assert (out.outcome, out.rev) == ("unchanged", 1)
    r = srow()
    assert (r["rev"], r["updated_at"], json.loads(r["field_ts"])) == (1, 1000, {"value": 2000})
    assert len(log_rows("setting")) == 1


def test_web_writes_stamp_stored_plus_one_when_the_clock_has_not_moved(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"a"'}, 1000))
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"b"'}, 1000))
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"c"'}, 1000))
    r = srow()
    assert (r["value"], r["rev"], json.loads(r["field_ts"])) == ('"c"', 3, {"value": 1002})


def test_device_stamps_are_stored_as_given_and_other_columns_keep_theirs(db):
    ref = new_uuid7()
    run(lambda c: tx.write_fields(c, M, U, ref, {"name": "n", "url": "https://h/"}, 1000))
    run(lambda c: tx.write_fields(c, M, U, ref, {"command": "node"}, 9000, "d", stamps={"command": 4242}))
    assert json.loads(mrow(ref)["field_ts"]) == {"name": 1000, "url": 1000, "args": 1000, "enabled": 1000, "command": 4242}


def test_only_given_columns_may_be_written(db):
    with pytest.raises(ValueError):
        run(lambda c: tx.write_fields(c, M, U, new_uuid7(), {"rev": 5}, 1000))


def test_tombstone_sets_deleted_at_bumps_rev_logs_once_and_repeats_write_nothing(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"a"'}, 1000))
    assert run(lambda c: tx.tombstone(c, S, U, "theme", 3000, "d")) == 2
    r = srow()
    assert (r["deleted_at"], r["rev"]) == (3000, 2)
    assert run(lambda c: tx.tombstone(c, S, U, "theme", 4000)) is None
    assert run(lambda c: tx.tombstone(c, S, U, "nope", 4000)) is None
    assert [x["rev"] for x in log_rows("setting")] == [1, 2]


def test_a_setting_is_revived_with_only_the_written_value_and_stamps(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"old"'}, 1000))
    run(lambda c: tx.tombstone(c, S, U, "theme", 2000))
    out = run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"new"'}, 3000, revive=True))
    assert (out.outcome, out.rev) == ("revived", 3)
    r = srow()
    assert (r["value"], r["rev"], r["deleted_at"], json.loads(r["field_ts"])) == ('"new"', 3, None, {"value": 3000})
    assert [x["rev"] for x in log_rows("setting")] == [1, 2, 3]


def test_a_tombstoned_setting_without_revive_stays_deleted(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"old"'}, 1000))
    run(lambda c: tx.tombstone(c, S, U, "theme", 2000))
    out = run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"new"'}, 3000))
    assert (out.outcome, out.rev) == ("entity_deleted", 2)
    assert srow()["deleted_at"] == 2000 and len(log_rows("setting")) == 2


def test_an_mcp_tombstone_is_not_revivable(db):
    ref = new_uuid7()
    run(lambda c: tx.write_fields(c, M, U, ref, {"name": "n", "url": "https://h/"}, 1000))
    run(lambda c: tx.tombstone(c, M, U, ref, 2000))
    out = run(lambda c: tx.write_fields(c, M, U, ref, {"name": "x"}, 3000, revive=True))
    assert out.outcome == "entity_deleted"
    assert mrow(ref)["name"] == "n" and len(log_rows("mcp_server")) == 2


def test_another_users_rows_are_never_read_or_written(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": '"u"'}, 1000))
    run(lambda c: tx.write_fields(c, S, V, "theme", {"value": '"v"'}, 1000))
    assert tx.read_row(make_connection().cursor(), S, V, "theme")["value"] == '"v"'
    assert run(lambda c: tx.tombstone(c, S, V, "theme", 2000)) == 2
    assert srow(U)["deleted_at"] is None and srow(U)["value"] == '"u"'
    assert tx.read_row(make_connection().cursor(), S, "user-w", "theme") is None
    assert run(lambda c: tx.count_live(c, S, U)) == 1 and run(lambda c: tx.count_live(c, S, V)) == 0


def test_count_live_excludes_tombstones(db):
    for key in ("a", "b", "c"):
        run(lambda c, key=key: tx.write_fields(c, S, U, key, {"value": "1"}, 1000))
    run(lambda c: tx.tombstone(c, S, U, "b", 2000))
    assert run(lambda c: tx.count_live(c, S, U)) == 2


def test_creating_a_uuid_owned_by_another_user_raises_an_integrity_error_naming_it(db):
    ref = new_uuid7()
    run(lambda c: tx.write_fields(c, M, V, ref, {"name": "theirs", "url": "https://h/"}, 1000))
    with pytest.raises(sqlite3.IntegrityError, match=r"mcp_servers\.uuid"):
        run(lambda c: tx.write_fields(c, M, U, ref, {"name": "mine", "url": "https://h/"}, 2000))


def test_the_guarded_write_rolls_back_only_the_item_on_a_uuid_conflict(db):
    taken, mine = new_uuid7(), new_uuid7()
    run(lambda c: tx.write_fields(c, M, V, taken, {"name": "theirs", "url": "https://h/"}, 1000))

    def both(c):
        first = tx.write_guarded(c, M, U, mine, {"name": "mine", "url": "https://h/"}, 2000)
        second = tx.write_guarded(c, M, U, taken, {"name": "x", "url": "https://h/"}, 2000)
        return first, second

    first, second = run(both)
    assert (first.outcome, second.outcome, second.rev) == ("created", "uuid_conflict", None)
    assert mrow(taken, V)["name"] == "theirs" and mrow(mine)["name"] == "mine"
    assert query("SELECT COUNT(*) AS n FROM mcp_servers WHERE uuid = ?", (taken,))[0]["n"] == 1
    assert len(log_rows("mcp_server")) == 2


def test_the_guarded_write_reraises_other_integrity_errors_and_the_push_rolls_back(db):
    run(lambda c: tx.write_fields(c, S, U, "keep", {"value": "1"}, 1000))

    def failing(c):
        tx.write_guarded(c, S, U, "other", {"value": "2"}, 2000)
        tx.write_guarded(c, M, U, new_uuid7(), {"url": "https://h/"}, 2000)  # name is NOT NULL

    with pytest.raises(sqlite3.IntegrityError, match="NOT NULL"):
        run(failing)
    assert [r["key"] for r in query("SELECT key FROM user_settings")] == ["keep"]


def test_a_failure_after_the_data_write_rolls_back_the_row_and_the_log_row(db):
    def fail(c):
        tx.write_fields(c, S, U, "theme", {"value": '"a"'}, 1000)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        run(fail)
    assert query("SELECT * FROM user_settings") == [] and log_rows("setting") == []


def test_a_field_ts_that_is_not_an_object_raises(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": "1"}, 1000))
    conn = make_connection()
    conn.execute("UPDATE user_settings SET field_ts = '[1]'")
    conn.commit()
    conn.close()
    with pytest.raises(UserDataError):  # the applier refuses the item, the route answers 400
        run(lambda c: tx.write_fields(c, S, U, "theme", {"value": "2"}, 2000))
    conn = make_connection()
    conn.execute("UPDATE user_settings SET field_ts = '{\"value\": \"x\"}'")
    conn.commit()
    conn.close()
    with pytest.raises(UserDataError):  # times must be integers: a string would fail the LWW comparison and a whole push
        run(lambda c: tx.write_fields(c, S, U, "theme", {"value": "2"}, 2000))


def test_a_tombstoned_row_with_damaged_stamps_can_still_be_revived(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": "1"}, 1000))
    run(lambda c: tx.tombstone(c, S, U, "theme", 2000))
    conn = make_connection()
    conn.execute("UPDATE user_settings SET field_ts = '[1]'")
    conn.commit()
    conn.close()
    assert run(lambda c: tx.write_fields(c, S, U, "theme", {"value": "2"}, 3000, revive=True)).outcome == "revived"
    assert json.loads(srow()["field_ts"]) == {"value": 3000}


def test_stamps_of_reads_empty_and_missing():
    assert tx.stamps_of({"field_ts": None}) == {} and tx.stamps_of({}) == {} and tx.stamps_of({"field_ts": '{"a": 1}'}) == {"a": 1}


def test_a_device_creation_stamps_unsent_columns_with_the_oldest_given_stamp(db):
    ref = new_uuid7()
    run(lambda c: tx.write_fields(c, M, U, ref, {"name": "n", "command": "node"}, 9000, stamps={"name": 1000, "command": 1500}))
    assert json.loads(mrow(ref)["field_ts"]) == {"name": 1000, "command": 1500, "url": 1000, "args": 1000, "enabled": 1000}


@pytest.mark.parametrize("raw", ["{", "[1]", '{"value": true}', '{"value": -1}', '{"value": 9223372036854775808}', '{"value": 1.5}', '{"value": "x"}',
                                 "[" * 5000])
def test_stamps_of_refuses_every_damaged_form(raw):
    with pytest.raises(UserDataError):
        tx.stamps_of({"field_ts": raw})
    assert tx.stamps_of({"field_ts": '{"value": 9223372036854775807}'}) == {"value": 9223372036854775807}


def test_a_non_revivable_tombstone_with_damaged_stamps_still_answers_entity_deleted(db):
    ref = new_uuid7()
    run(lambda c: tx.write_fields(c, M, U, ref, {"name": "n", "url": "https://h/"}, 1000))
    run(lambda c: tx.tombstone(c, M, U, ref, 2000))
    conn = make_connection()
    conn.execute("UPDATE mcp_servers SET field_ts = '[1]'")
    conn.commit()
    conn.close()
    assert run(lambda c: tx.write_fields(c, M, U, ref, {"name": "x"}, 3000)).outcome == "entity_deleted"


def test_a_web_stamp_never_passes_the_largest_stored_integer(db):
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": "1"}, 1000))
    conn = make_connection()
    conn.execute("UPDATE user_settings SET field_ts = '{\"value\": 9223372036854775807}'")
    conn.commit()
    conn.close()
    run(lambda c: tx.write_fields(c, S, U, "theme", {"value": "2"}, 2000))
    assert json.loads(srow()["field_ts"]) == {"value": 9223372036854775807}


# --- skills, personas and memories (the options of the tables that existed before sync) ---------------------------------------------

K, P, Y = tx.TABLES["skill"], tx.TABLES["persona"], tx.TABLES["memory"]


def srow_of(table, ref, user=U):
    return query(f"SELECT * FROM {table} WHERE user_id = ? AND uuid = ?", (user, ref))[0]


def skill(**kw):
    return {"name": "code-review", "description": "d", "instructions": "i", **kw}


def persona(**kw):
    return {"name": "Aria", "content": "c", **kw}


def test_the_new_descriptors_name_real_columns(db):
    for desc in (K, P, Y):
        names = {r["name"] for r in query(f"PRAGMA table_info({desc.table})")}
        assert {desc.identity, "id", "rev", "deleted_at", "field_ts", "user_id", desc.time_column, *desc.columns} <= names


def test_a_skill_is_created_with_id_equal_to_uuid_seconds_timestamp_and_one_log_row(db):
    ref = new_uuid7()
    out = run(lambda c: tx.write_fields(c, K, U, ref, {"name": "a", "description": "d"}, 5_000_500, "dev-1"))
    assert (out.outcome, out.rev) == ("created", 1)
    row = srow_of("skills", ref)
    assert (row["id"], row["instructions"], row["timestamp"], row["rev"]) == (ref, "", 5000.5, 1)
    assert set(json.loads(row["field_ts"])) == {"name", "description", "instructions"}
    [log] = log_rows("skill", ref)
    assert (log["rev"], log["origin_device_id"], log["changed_at"]) == (1, "dev-1", 5_000_500)


def test_timestamp_moves_only_when_a_value_changes_and_a_tombstone_touches_it(db):
    ref = new_uuid7()
    run(lambda c: tx.write_fields(c, Y, U, ref, {"content": "c", "tag": "t"}, 1_000_000))
    run(lambda c: tx.write_fields(c, Y, U, ref, {"tag": "t"}, 2_000_000, stamps={"tag": 2_000_000}))
    assert (srow_of("memories", ref)["timestamp"], srow_of("memories", ref)["rev"]) == (1000.0, 1)
    run(lambda c: tx.write_fields(c, Y, U, ref, {"tag": "u"}, 3_000_000, stamps={"tag": 3_000_000}))
    assert (srow_of("memories", ref)["timestamp"], srow_of("memories", ref)["rev"]) == (3000.0, 2)
    assert run(lambda c: tx.tombstone(c, Y, U, ref, 4_000_000)) == 3
    row = srow_of("memories", ref)
    assert (row["timestamp"], row["deleted_at"]) == (4000.0, 4_000_000)
    assert [r["rev"] for r in log_rows("memory", ref)] == [1, 2, 3]


def test_a_tombstoned_skill_frees_its_name_and_a_live_one_does_not(db):
    a, b = new_uuid7(), new_uuid7()
    run(lambda c: tx.write_fields(c, K, U, a, skill(), 1000))
    assert run(lambda c: tx.name_taken(c, K, U, b, "code-review")) is True
    assert run(lambda c: tx.name_taken(c, K, U, a, "code-review")) is False  # its own row
    assert run(lambda c: tx.name_taken(c, K, U, b, "Code-Review")) is False  # exact
    assert run(lambda c: tx.name_taken(c, K, V, b, "code-review")) is False  # another user
    run(lambda c: tx.tombstone(c, K, U, a, 2000))
    assert run(lambda c: tx.name_taken(c, K, U, b, "code-review")) is False
    assert run(lambda c: tx.write_fields(c, K, U, b, skill(), 3000)).outcome == "created"


def test_persona_names_are_folded_and_trimmed(db):
    a, b = new_uuid7(), new_uuid7()
    run(lambda c: tx.write_fields(c, P, U, a, persona(), 1000))
    for clash in ("Aria", "aria", "ARIA", "  Aria "):
        assert run(lambda c: tx.name_taken(c, P, U, b, clash)) is True
    assert run(lambda c: tx.name_taken(c, P, U, a, "ARIA")) is False  # a case-only rename of its own row
    assert run(lambda c: tx.name_taken(c, P, V, b, "Aria")) is False
    with pytest.raises(ValueError):
        run(lambda c: tx.name_taken(c, Y, U, b, "x"))


def test_the_skills_name_index_violation_is_a_name_conflict_and_other_users_may_share_names(db):
    a, b, c_ = new_uuid7(), new_uuid7(), new_uuid7()
    run(lambda c: tx.write_fields(c, K, U, a, skill(), 1000))
    assert run(lambda c: tx.write_fields(c, K, V, c_, skill(), 1000)).outcome == "created"
    # the check is the caller's; skip it to prove the backstop
    out = run(lambda c: tx.write_guarded(c, K, U, b, skill(), 2000))
    assert out.outcome == "name_conflict" and query("SELECT COUNT(*) AS n FROM skills WHERE user_id = ?", (U,))[0]["n"] == 1
    assert len(log_rows("skill")) == 2


def test_a_uuid_owned_by_another_user_is_a_uuid_conflict_for_every_new_table(db):
    for desc, fields in ((K, skill()), (P, persona()), (Y, {"content": "c", "tag": "t"})):
        ref = new_uuid7()
        run(lambda c: tx.write_fields(c, desc, V, ref, fields, 1000))
        out = run(lambda c: tx.write_guarded(c, desc, U, ref, {**fields, "name": "other"} if "name" in fields else fields, 2000))
        assert out.outcome == "uuid_conflict", desc.table


def test_a_default_persona_clears_the_other_default_with_a_stamp_and_a_log_row(db):
    a, b = new_uuid7(), new_uuid7()
    run(lambda c: tx.write_fields(c, P, U, a, persona(is_default=1), 1000, "dev-1", stamps={k: 900 for k in (*P.columns,)}))
    out = run(lambda c: tx.write_fields(c, P, U, b, persona(name="Bo", is_default=1), 5000, "dev-2"))
    assert out.outcome == "created"
    first = srow_of("personas", a)
    assert (first["is_default"], first["rev"], first["timestamp"]) == (0, 2, 5.0)
    assert json.loads(first["field_ts"])["is_default"] == 5000
    assert srow_of("personas", b)["is_default"] == 1
    assert [(r["rev"], r["origin_device_id"]) for r in log_rows("persona", a)] == [(1, "dev-1"), (2, "dev-2")]
    assert len(log_rows("persona", b)) == 1


def test_an_exclusive_default_is_set_by_an_update_and_a_repeat_changes_nothing(db):
    a, b = new_uuid7(), new_uuid7()
    run(lambda c: tx.write_fields(c, P, U, a, persona(is_default=1), 1000))
    run(lambda c: tx.write_fields(c, P, U, b, persona(name="Bo"), 2000))
    run(lambda c: tx.write_fields(c, P, U, b, {"is_default": 1}, 3000, stamps={"is_default": 3000}))
    assert (srow_of("personas", a)["is_default"], srow_of("personas", b)["is_default"]) == (0, 1)
    before = len(log_rows("persona"))
    out = run(lambda c: tx.write_fields(c, P, U, b, {"is_default": 1}, 4000, stamps={"is_default": 4000}))
    assert out.outcome == "unchanged" and len(log_rows("persona")) == before
    run(lambda c: tx.write_fields(c, P, U, b, {"is_default": 0}, 5000, stamps={"is_default": 5000}))
    assert srow_of("personas", a)["is_default"] == 0  # a write of 0 clears nothing


def test_the_exclusive_clear_skips_tombstoned_and_foreign_personas(db):
    dead, theirs, mine = new_uuid7(), new_uuid7(), new_uuid7()
    run(lambda c: tx.write_fields(c, P, U, dead, persona(name="Dead", is_default=1), 1000))
    run(lambda c: tx.tombstone(c, P, U, dead, 1500))
    run(lambda c: tx.write_fields(c, P, V, theirs, persona(is_default=1), 1000))
    run(lambda c: tx.write_fields(c, P, U, mine, persona(is_default=1), 2000))
    assert srow_of("personas", dead)["is_default"] == 1 and srow_of("personas", dead)["rev"] == 2
    assert srow_of("personas", theirs, V)["is_default"] == 1 and srow_of("personas", theirs, V)["rev"] == 1


def test_a_failure_after_the_sibling_clear_rolls_back_the_row_the_sibling_and_the_logs(db):
    a, b = new_uuid7(), new_uuid7()
    run(lambda c: tx.write_fields(c, P, U, a, persona(is_default=1), 1000))
    before = len(log_rows("persona"))

    def fail(c):
        tx.write_fields(c, P, U, b, persona(name="Bo", is_default=1), 2000)
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        run(fail)
    assert srow_of("personas", a)["is_default"] == 1 and len(log_rows("persona")) == before
    assert query("SELECT * FROM personas WHERE uuid = ?", (b,)) == []


def test_a_damaged_sibling_stamp_raises_and_the_guarded_write_rolls_back(db):
    a, b = new_uuid7(), new_uuid7()
    run(lambda c: tx.write_fields(c, P, U, a, persona(is_default=1), 1000))
    conn = make_connection()
    conn.execute("UPDATE personas SET field_ts = '[1]' WHERE uuid = ?", (a,))
    conn.commit()
    conn.close()
    with pytest.raises(UserDataError):
        run(lambda c: tx.write_guarded(c, P, U, b, persona(name="Bo", is_default=1), 2000))
    assert query("SELECT * FROM personas WHERE uuid = ?", (b,)) == []


def test_tombstones_of_the_new_tables_are_terminal(db):
    for desc, fields in ((K, skill()), (P, persona()), (Y, {"content": "c", "tag": "t"})):
        ref = new_uuid7()
        run(lambda c: tx.write_fields(c, desc, U, ref, fields, 1000))
        run(lambda c: tx.tombstone(c, desc, U, ref, 2000))
        out = run(lambda c: tx.write_fields(c, desc, U, ref, {"description" if desc is K else "content": "z"}, 3000, revive=True))
        assert out.outcome == "entity_deleted", desc.table
