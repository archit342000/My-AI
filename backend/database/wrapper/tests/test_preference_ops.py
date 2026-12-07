import os
import pytest
import tempfile
import shutil
from unittest.mock import patch
from backend.database.init_db import init_db
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.uuid7 import is_uuid7
from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, restamped, rising_clock, row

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

def test_preference_ops(temp_db):
    db = temp_db
    pref_id = db.add_preference(
        content="AI tone should be professional",
        tag="style", user_id="u1")
    assert pref_id is not None
    
    prefs = db.get_all_preferences(user_id="u1")
    assert len(prefs) > 0
    assert any(p['id'] == pref_id and p['tag'] == "style" for p in prefs)
    
    db.delete_preference(pref_id, user_id="u1")
    assert not any(p['id'] == pref_id for p in db.get_all_preferences(user_id="u1"))

    # Test update_preference
    pref_id_2 = db.add_preference("Test content", "test_tag", user_id="u1")
    res = db.update_preference(pref_id_2, "Updated content", "updated_tag", user_id="u1")
    assert res is True
    prefs = db.get_all_preferences(user_id="u1")
    updated_pref = next((p for p in prefs if p['id'] == pref_id_2), None)
    assert updated_pref is not None
    assert updated_pref['content'] == "Updated content"
    assert updated_pref['tag'] == "updated_tag"

    # Test clear_preferences
    db.add_preference("Another", "another_tag", user_id="u1")
    assert len(db.get_all_preferences(user_id="u1")) >= 2
    res = db.clear_preferences(user_id="u1")
    assert res > 0
    assert len(db.get_all_preferences(user_id="u1")) == 0


def test_preferences_are_per_user(temp_db):
    db = temp_db
    ia = db.add_preference("A likes tea", "drink", user_id="pa")
    ib = db.add_preference("B likes coffee", "drink", user_id="pb")
    assert [p["id"] for p in db.get_all_preferences("pa")] == [ia]
    assert [p["id"] for p in db.get_all_preferences("pb")] == [ib]
    # a foreign id is "not found": nothing is changed
    assert db.update_preference(ia, "stolen", "x", user_id="pb") is False
    assert db.delete_preference(ia, user_id="pb") is False
    assert db.get_all_preferences("pa")[0]["content"] == "A likes tea"
    # clearing one user's preferences leaves the other's
    assert db.clear_preferences("pa") == 1
    assert db.get_all_preferences("pa") == []
    assert [p["id"] for p in db.get_all_preferences("pb")] == [ib]


def test_preferences_refuse_an_empty_user_id(temp_db):
    for call in (lambda: temp_db.get_all_preferences(""), lambda: temp_db.add_preference("c", "t", user_id=""),
                 lambda: temp_db.update_preference("i", "c", "t", user_id=None), lambda: temp_db.delete_preference("i", user_id=""),
                 lambda: temp_db.clear_preferences("")):
        with pytest.raises(ValueError):
            call()



# ---------------------------------------------------------------------------
# Sync bookkeeping (MA-119)
# ---------------------------------------------------------------------------


def test_memory_create_update_delete_bookkeeping():
    with migrated_db() as db:
        pid = db.add_preference("likes tea", "food", "u1")
        memory = row("memories", pid)
        assert is_uuid7(memory["uuid"]) and memory["rev"] == 1
        assert db.update_preference(pid, "likes tea", "food", "u1") is True  # equal: nothing
        assert row("memories", pid)["rev"] == 1
        with rising_clock():
            db.update_preference(pid, "likes coffee", "food", "u1")
        updated = row("memories", pid)
        assert updated["rev"] == 2 and restamped(memory, updated) == {"content"}
        assert db.delete_preference(pid, "u1") is True
        assert row("memories", pid)["deleted_at"] and db.get_all_preferences("u1") == []
        assert [r["rev"] for r in log_rows("memory", memory["uuid"])] == [1, 2, 3]
        assert db.delete_preference(pid, "u1") is False and db.update_preference(pid, "x", "y", "u1") is False


def test_clear_preferences_tombstones_live_rows_only_and_counts_them():
    with migrated_db() as db:
        keep_out = db.add_preference("old", "t", "u1")
        db.delete_preference(keep_out, "u1")
        db.add_preference("a", "t", "u1")
        db.add_preference("b", "t", "u1")
        other = db.add_preference("c", "t", "u2")
        assert db.clear_preferences("u1") == 2
        assert db.get_all_preferences("u1") == [] and len(db.get_all_preferences("u2")) == 1
        assert row("memories", other)["rev"] == 1 and row("memories", keep_out)["rev"] == 2
